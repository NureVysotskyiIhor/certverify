// SPDX-License-Identifier: MIT
pragma solidity 0.8.28;

import {AccessControl} from "@openzeppelin/contracts/access/AccessControl.sol";
import {Pausable} from "@openzeppelin/contracts/utils/Pausable.sol";
import {ICertificateToken} from "../interfaces/ICertificateToken.sol";
import {IVerificationJournal} from "../interfaces/IVerificationJournal.sol";

/// @title Версія журналу за проєктом ЛР 1: поля впаковано, адреса власника зберігається. Лише для порівняння газу
contract JournalWithHolder is IVerificationJournal, AccessControl, Pausable {
    /// @notice Роль сервісу-оракула
    bytes32 public constant ORACLE_ROLE = keccak256("ORACLE_ROLE");
    /// @notice Роль, яка реєструє і вимикає версії моделі
    bytes32 public constant MODEL_ADMIN_ROLE = keccak256("MODEL_ADMIN_ROLE");
    /// @notice Роль, яка вмикає і вимикає аварійну зупинку
    bytes32 public constant PAUSER_ROLE = keccak256("PAUSER_ROLE");

    /// @notice Скільки часу власник має на відповідь
    uint40 public constant CONSENT_PERIOD = 7 days;
    /// @notice Скільки часу роботодавець має на подання скана
    uint40 public constant SCAN_PERIOD = 7 days;
    /// @notice Скільки часу оракул має на рішення
    uint40 public constant ANALYSIS_PERIOD = 1 days;
    /// @notice Найбільша ймовірність, 100 % у базисних пунктах
    uint16 public constant MAX_SCORE = 10_000;
    /// @notice Найбільша кількість записів на одній сторінці
    uint256 public constant MAX_PAGE = 50;

    /// @notice Контракт сертифікатів
    ICertificateToken public immutable certificates;
    /// @notice Кількість запитів; номери починаються з 1
    uint256 public requestCount;
    /// @notice Кількість версій моделі; номери починаються з 1
    uint32 public modelCount;

    struct Stored {
        address employer;
        uint40 deadline;
        State state;
        address holder;
        uint16 scoreBps;
        uint32 modelVersion;
        uint256 tokenId;
        bytes32 scanHash;
        bytes32 reportHash;
    }

    mapping(uint256 requestId => Stored request) private _requests;
    mapping(uint32 version => Model model) private _models;

    /// @param certificates_ Контракт сертифікатів
    /// @param admin Адміністратор, який також реєструє моделі та вмикає зупинку
    /// @param oracle Адреса сервісу-оракула
    constructor(ICertificateToken certificates_, address admin, address oracle) {
        if (address(certificates_) == address(0) || admin == address(0) || oracle == address(0)) revert ZeroAddress();
        certificates = certificates_;
        _grantRole(DEFAULT_ADMIN_ROLE, admin);
        _grantRole(MODEL_ADMIN_ROLE, admin);
        _grantRole(PAUSER_ROLE, admin);
        _grantRole(ORACLE_ROLE, oracle);
    }

    // ------------------------------------------------- Запит і згода власника

    /// @inheritdoc IVerificationJournal
    function createRequest(uint256 tokenId, bytes32 purposeHash) external whenNotPaused returns (uint256 requestId) {
        address holder = certificates.ownerOf(tokenId);
        requestId = ++requestCount;
        Stored storage request = _requests[requestId];
        request.employer = msg.sender;
        request.deadline = uint40(block.timestamp) + CONSENT_PERIOD;
        request.state = State.Requested;
        request.tokenId = tokenId;
        request.holder = holder;
        emit RequestCreated(requestId, tokenId, msg.sender, purposeHash);
    }

    /// @inheritdoc IVerificationJournal
    function giveConsent(uint256 requestId) external whenNotPaused {
        Stored storage request = _requireState(requestId, State.Requested);
        _requireHolder(request);
        _requireInTime(request);
        request.state = State.Consented;
        request.deadline = uint40(block.timestamp) + SCAN_PERIOD;
        emit ConsentGiven(requestId);
    }

    /// @inheritdoc IVerificationJournal
    function decline(uint256 requestId) external {
        _decline(requestId, State.Requested);
    }

    /// @inheritdoc IVerificationJournal
    function withdrawConsent(uint256 requestId) external {
        _decline(requestId, State.Consented);
    }

    // ------------------------------------------------------- Перевірка скана

    /// @inheritdoc IVerificationJournal
    function submitScan(uint256 requestId, bytes32 scanHash) external whenNotPaused {
        Stored storage request = _requireState(requestId, State.Consented);
        if (msg.sender != request.employer) revert NotEmployer(msg.sender);
        _requireInTime(request);
        if (scanHash == bytes32(0)) revert EmptyHash();

        ICertificateToken.Certificate memory certificate = certificates.certificateOf(request.tokenId);
        request.scanHash = scanHash;
        if (certificate.revoked) {
            request.state = State.Revoked;
            emit RequestCompleted(requestId, State.Revoked);
        } else if (certificate.scanHash == scanHash) {
            request.state = State.Verified;
            emit RequestCompleted(requestId, State.Verified);
        } else {
            request.state = State.Analyzing;
            request.deadline = uint40(block.timestamp) + ANALYSIS_PERIOD;
            emit ScanSubmitted(requestId, scanHash);
        }
    }

    /// @inheritdoc IVerificationJournal
    /// @dev Пауза зупиняє і оракул: якщо його ключ викрадено, це найшвидший захист
    function submitVerdict(
        uint256 requestId, bool tampered, uint16 scoreBps, uint32 modelVersion, bytes32 inputHash, bytes32 reportHash
    ) external whenNotPaused onlyRole(ORACLE_ROLE) {
        Stored storage request = _requireState(requestId, State.Analyzing);
        _requireInTime(request);
        if (scoreBps > MAX_SCORE) revert InvalidScore(scoreBps);
        if (!_models[modelVersion].active) revert UnknownModel(modelVersion);
        bytes32 expected = request.scanHash;
        if (inputHash != expected) revert InputHashMismatch(expected, inputHash);
        if (reportHash == bytes32(0)) revert EmptyHash();

        request.state = tampered ? State.Suspicious : State.Clean;
        request.scoreBps = scoreBps;
        request.modelVersion = modelVersion;
        request.reportHash = reportHash;
        emit VerdictSubmitted(requestId, tampered, scoreBps, modelVersion, inputHash, reportHash);
    }

    /// @inheritdoc IVerificationJournal
    function expire(uint256 requestId) external {
        Stored storage request = _requests[requestId];
        State current = request.state;
        if (current != State.Requested && current != State.Consented && current != State.Analyzing) {
            revert InvalidState(requestId, current);
        }
        if (block.timestamp <= request.deadline) revert DeadlineNotReached(uint40(request.deadline));
        request.state = State.Expired;
        emit RequestExpired(requestId);
    }

    // -------------------------------------------------------- Адміністрування

    /// @inheritdoc IVerificationJournal
    function registerModel(bytes32 modelHash, string calldata uri)
        external
        onlyRole(MODEL_ADMIN_ROLE)
        returns (uint32 version)
    {
        if (modelHash == bytes32(0)) revert EmptyHash();
        version = ++modelCount;
        _models[version] = Model(uint40(block.timestamp), true, modelHash, uri);
        emit ModelRegistered(version, modelHash, uri);
    }

    /// @inheritdoc IVerificationJournal
    function deactivateModel(uint32 version) external onlyRole(MODEL_ADMIN_ROLE) {
        if (!_models[version].active) revert UnknownModel(version);
        _models[version].active = false;
        emit ModelDeactivated(version);
    }

    /// @inheritdoc IVerificationJournal
    function replaceOracle(address oldOracle, address newOracle) external onlyRole(DEFAULT_ADMIN_ROLE) {
        if (newOracle == address(0)) revert ZeroAddress();
        if (!_revokeRole(ORACLE_ROLE, oldOracle)) revert NotOracle(oldOracle);
        _grantRole(ORACLE_ROLE, newOracle);
        emit OracleReplaced(oldOracle, newOracle);
    }

    /// @notice Вмикає аварійну зупинку
    function pause() external onlyRole(PAUSER_ROLE) {
        _pause();
    }

    /// @notice Вимикає аварійну зупинку
    function unpause() external onlyRole(PAUSER_ROLE) {
        _unpause();
    }

    // --------------------------------------------------------------- Читання

    /// @inheritdoc IVerificationJournal
    function getRequest(uint256 requestId) external view returns (Request memory) {
        return _view(_requests[requestId]);
    }

    /// @inheritdoc IVerificationJournal
    function getRequests(uint256 firstId, uint256 limit) external view returns (Request[] memory page) {
        uint256 total = requestCount;
        if (limit > MAX_PAGE) limit = MAX_PAGE;
        if (firstId == 0) firstId = 1;
        if (firstId > total) return page;
        uint256 rest = total - firstId + 1;
        uint256 size = rest < limit ? rest : limit;
        page = new Request[](size);
        for (uint256 i = 0; i < size; ++i) {
            page[i] = _view(_requests[firstId + i]);
        }
    }

    /// @inheritdoc IVerificationJournal
    function getModel(uint32 version) external view returns (Model memory) {
        return _models[version];
    }

    // -------------------------------------------------------------- Внутрішні

    function _view(Stored storage r) private view returns (Request memory) {
        return Request(
            r.employer, uint40(r.deadline), r.state, uint16(r.scoreBps), uint32(r.modelVersion), r.tokenId, r.scanHash, r.reportHash
        );
    }

    function _requireState(uint256 requestId, State expected) private view returns (Stored storage request) {
        request = _requests[requestId];
        if (request.state != expected) revert InvalidState(requestId, request.state);
    }

    function _requireHolder(Stored storage request) private view {
        if (request.holder != msg.sender) revert NotHolder(msg.sender);
    }

    function _requireInTime(Stored storage request) private view {
        if (block.timestamp > request.deadline) revert DeadlinePassed(uint40(request.deadline));
    }

    /// @dev Працює і під час паузи: власник завжди може відмовити
    function _decline(uint256 requestId, State expected) private {
        Stored storage request = _requireState(requestId, expected);
        _requireHolder(request);
        request.state = State.Declined;
        emit RequestDeclined(requestId);
    }
}
