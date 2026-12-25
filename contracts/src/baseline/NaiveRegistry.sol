// SPDX-License-Identifier: MIT
pragma solidity 0.8.28;

/// @title Видача з пошуком дубліката перебором масиву. Лише для порівняння газу: у системі не використовується
contract NaiveRegistry {
    /// @notice Хеші виданих сертифікатів
    bytes32[] public scans;

    /// @notice Такий хеш уже записано
    error DuplicateScan(bytes32 scanHash);

    /// @notice Записує хеш, якщо його ще немає
    /// @param scanHash SHA-256 файлу
    function issue(bytes32 scanHash) external {
        uint256 count = scans.length;
        for (uint256 i = 0; i < count; ++i) {
            if (scans[i] == scanHash) revert DuplicateScan(scanHash);
        }
        scans.push(scanHash);
    }
}
