// SPDX-License-Identifier: MIT
pragma solidity 0.8.28;

/// @title Реєстр акредитованих закладів освіти
interface IInstitutionRegistry {
    enum Status { None, Active, Suspended, Revoked }

    struct Institution {
        Status status;
        uint40 accreditedUntil;
        bytes32 profileHash; // хеш назви та реквізитів, самі дані поза ланцюгом
    }

    /// @notice Заклад акредитовано або акредитацію продовжено
    event InstitutionAccredited(address indexed institution, uint40 accreditedUntil, bytes32 profileHash);
    /// @notice Змінено статус закладу
    event InstitutionStatusChanged(address indexed institution, Status status);

    /// @notice Нульова адреса
    error ZeroAddress();
    /// @notice Строк акредитації вже минув
    error InvalidPeriod(uint40 accreditedUntil);
    /// @notice Дія недоступна в поточному статусі закладу
    error InvalidStatus(address institution, Status current);

    /// @notice Акредитує заклад або продовжує акредитацію. Лише ACCREDITOR_ROLE
    /// @param institution Адреса закладу
    /// @param accreditedUntil До якого часу діє акредитація
    /// @param profileHash Хеш реквізитів закладу
    function accredit(address institution, uint40 accreditedUntil, bytes32 profileHash) external;
    /// @notice Тимчасово зупиняє право видачі. Лише ACCREDITOR_ROLE
    function suspend(address institution) external;
    /// @notice Повертає право видачі після зупинки. Лише ACCREDITOR_ROLE
    function resume(address institution) external;
    /// @notice Остаточно відкликає акредитацію. Лише ACCREDITOR_ROLE
    function revokeAccreditation(address institution) external;
    /// @notice Чи має заклад право видавати сертифікати зараз
    function isAccredited(address institution) external view returns (bool);
    /// @notice Дані закладу
    function institutionOf(address institution) external view returns (Institution memory);
}
