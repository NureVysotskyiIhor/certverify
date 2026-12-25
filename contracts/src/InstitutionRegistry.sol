// SPDX-License-Identifier: MIT
pragma solidity 0.8.28;

import {AccessControl} from "@openzeppelin/contracts/access/AccessControl.sol";
import {IInstitutionRegistry} from "./interfaces/IInstitutionRegistry.sol";

/// @title Реєстр акредитованих закладів освіти
/// @notice Визначає, хто має право видавати сертифікати
contract InstitutionRegistry is IInstitutionRegistry, AccessControl {
    /// @notice Роль органу, який акредитує заклади
    bytes32 public constant ACCREDITOR_ROLE = keccak256("ACCREDITOR_ROLE");

    mapping(address institution => Institution data) private _institutions;

    /// @param admin Адміністратор, який також стає першим акредитатором
    constructor(address admin) {
        if (admin == address(0)) revert ZeroAddress();
        _grantRole(DEFAULT_ADMIN_ROLE, admin);
        _grantRole(ACCREDITOR_ROLE, admin);
    }

    /// @inheritdoc IInstitutionRegistry
    /// @dev Зупинений заклад спершу треба відновити через resume, а відкликання акредитації остаточне
    function accredit(address institution, uint40 accreditedUntil, bytes32 profileHash)
        external
        onlyRole(ACCREDITOR_ROLE)
    {
        if (institution == address(0)) revert ZeroAddress();
        if (accreditedUntil <= block.timestamp) revert InvalidPeriod(accreditedUntil);
        Status current = _institutions[institution].status;
        if (current != Status.None && current != Status.Active) revert InvalidStatus(institution, current);
        _institutions[institution] = Institution(Status.Active, accreditedUntil, profileHash);
        emit InstitutionAccredited(institution, accreditedUntil, profileHash);
    }

    /// @inheritdoc IInstitutionRegistry
    function suspend(address institution) external onlyRole(ACCREDITOR_ROLE) {
        _changeStatus(institution, Status.Active, Status.Suspended);
    }

    /// @inheritdoc IInstitutionRegistry
    function resume(address institution) external onlyRole(ACCREDITOR_ROLE) {
        _changeStatus(institution, Status.Suspended, Status.Active);
    }

    /// @inheritdoc IInstitutionRegistry
    function revokeAccreditation(address institution) external onlyRole(ACCREDITOR_ROLE) {
        Status current = _institutions[institution].status;
        if (current != Status.Active && current != Status.Suspended) revert InvalidStatus(institution, current);
        _institutions[institution].status = Status.Revoked;
        emit InstitutionStatusChanged(institution, Status.Revoked);
    }

    /// @inheritdoc IInstitutionRegistry
    function isAccredited(address institution) external view returns (bool) {
        Institution storage data = _institutions[institution];
        return data.status == Status.Active && block.timestamp <= data.accreditedUntil;
    }

    /// @inheritdoc IInstitutionRegistry
    function institutionOf(address institution) external view returns (Institution memory) {
        return _institutions[institution];
    }

    function _changeStatus(address institution, Status expected, Status next) private {
        Status current = _institutions[institution].status;
        if (current != expected) revert InvalidStatus(institution, current);
        _institutions[institution].status = next;
        emit InstitutionStatusChanged(institution, next);
    }
}
