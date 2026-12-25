// SPDX-License-Identifier: MIT
pragma solidity 0.8.28;

/// @title Запити на перевірку, згоди власників і рішення моделі
interface IVerificationJournal {
    enum State {
        None, // запиту не існує
        Requested, // очікує відповіді власника
        Consented, // власник дозволив, очікується скан
        Declined, // власник відмовив або скасував згоду
        Verified, // хеш збігся
        Revoked, // сертифікат відкликано закладом
        Analyzing, // хеш інший, очікується рішення моделі
        Clean, // модель не знайшла слідів правки
        Suspicious, // модель знайшла сліди правки
        Expired // строк етапу минув
    }

    /// @dev Перший слот: 20 + 5 + 1 + 2 + 4 = 32 байти. Власника не зберігаємо: токен непередаваний, його дає ownerOf
    struct Request {
        address employer;
        uint40 deadline; // строк поточного етапу
        State state;
        uint16 scoreBps; // ймовірність правки, 10 000 = 100 %
        uint32 modelVersion;
        uint256 tokenId;
        bytes32 scanHash; // хеш вхідних даних моделі
        bytes32 reportHash; // хеш звіту моделі
    }

    struct Model {
        uint40 registeredAt;
        bool active;
        bytes32 modelHash;
        string uri;
    }

    /// @notice Роботодавець просить дозволу на перевірку
    event RequestCreated(uint256 indexed requestId, uint256 indexed tokenId, address indexed employer, bytes32 purposeHash);
    /// @notice Власник дозволив перевірку
    event ConsentGiven(uint256 indexed requestId);
    /// @notice Власник відмовив або скасував згоду
    event RequestDeclined(uint256 indexed requestId);
    /// @notice Хеш скана не збігся із сертифікатом, потрібне рішення моделі
    event ScanSubmitted(uint256 indexed requestId, bytes32 scanHash);
    /// @notice Запит завершено без моделі: Verified або Revoked
    event RequestCompleted(uint256 indexed requestId, State result);
    /// @notice Оракул записав рішення моделі
    event VerdictSubmitted(
        uint256 indexed requestId, bool tampered, uint16 scoreBps, uint32 modelVersion, bytes32 inputHash, bytes32 reportHash
    );
    /// @notice Строк етапу минув, запит закрито
    event RequestExpired(uint256 indexed requestId);
    /// @notice Зареєстровано версію моделі
    event ModelRegistered(uint32 indexed version, bytes32 modelHash, string uri);
    /// @notice Версію моделі вимкнено
    event ModelDeactivated(uint32 indexed version);
    /// @notice Змінено адресу оракула
    event OracleReplaced(address indexed oldOracle, address indexed newOracle);

    /// @notice Нульова адреса
    error ZeroAddress();
    /// @notice Нульовий хеш
    error EmptyHash();
    /// @notice Дія недоступна в поточному стані запиту
    error InvalidState(uint256 requestId, State current);
    /// @notice Дію може виконати лише власник сертифіката
    error NotHolder(address caller);
    /// @notice Дію може виконати лише роботодавець, який створив запит
    error NotEmployer(address caller);
    /// @notice Строк етапу минув
    error DeadlinePassed(uint40 deadline);
    /// @notice Строк етапу ще не минув
    error DeadlineNotReached(uint40 deadline);
    /// @notice Версії моделі немає або її вимкнено
    error UnknownModel(uint32 version);
    /// @notice Модель аналізувала не той файл, який подав роботодавець
    error InputHashMismatch(bytes32 expected, bytes32 actual);
    /// @notice Ймовірність більша за 100 %
    error InvalidScore(uint16 scoreBps);
    /// @notice Адреса, яку замінюють, не є оракулом
    error NotOracle(address account);

    /// @notice Роботодавець просить дозволу перевірити сертифікат
    /// @param tokenId Номер сертифіката
    /// @param purposeHash Хеш мети перевірки
    /// @return requestId Номер запиту
    function createRequest(uint256 tokenId, bytes32 purposeHash) external returns (uint256 requestId);
    /// @notice Власник дозволяє перевірку
    function giveConsent(uint256 requestId) external;
    /// @notice Власник відмовляє
    function decline(uint256 requestId) external;
    /// @notice Власник скасовує згоду, доки скан не подано
    function withdrawConsent(uint256 requestId) external;
    /// @notice Роботодавець подає хеш скана; контракт одразу звіряє його із сертифікатом
    /// @param scanHash SHA-256 поданого файлу
    function submitScan(uint256 requestId, bytes32 scanHash) external;
    /// @notice Оракул записує рішення моделі. Лише ORACLE_ROLE
    /// @param tampered Чи знайдено сліди правки
    /// @param scoreBps Ймовірність правки в базисних пунктах
    /// @param modelVersion Версія моделі з реєстру
    /// @param inputHash SHA-256 файлу, який аналізувала модель
    /// @param reportHash SHA-256 повного звіту моделі
    function submitVerdict(
        uint256 requestId, bool tampered, uint16 scoreBps, uint32 modelVersion, bytes32 inputHash, bytes32 reportHash
    ) external;
    /// @notice Закриває запит, строк якого минув. Може викликати будь-хто
    function expire(uint256 requestId) external;
    /// @notice Реєструє версію моделі. Лише MODEL_ADMIN_ROLE
    /// @param modelHash SHA-256 файлу моделі
    /// @param uri Де лежать файл і картка моделі
    /// @return version Номер версії, починаючи з 1
    function registerModel(bytes32 modelHash, string calldata uri) external returns (uint32 version);
    /// @notice Забороняє нові рішення цієї версії. Лише MODEL_ADMIN_ROLE
    function deactivateModel(uint32 version) external;
    /// @notice Замінює адресу оракула. Лише DEFAULT_ADMIN_ROLE
    function replaceOracle(address oldOracle, address newOracle) external;
    /// @notice Дані запиту
    function getRequest(uint256 requestId) external view returns (Request memory);
    /// @notice Сторінка запитів, починаючи з номера firstId
    /// @param limit Кількість записів, не більше MAX_PAGE
    function getRequests(uint256 firstId, uint256 limit) external view returns (Request[] memory);
    /// @notice Дані версії моделі
    function getModel(uint32 version) external view returns (Model memory);
}
