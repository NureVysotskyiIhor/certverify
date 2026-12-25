// SPDX-License-Identifier: MIT
pragma solidity 0.8.28;

/// @title ERC-5192: мінімальний інтерфейс непередаваних токенів
interface IERC5192 {
    /// @notice Токен заблоковано, передати його не можна
    event Locked(uint256 tokenId);
    /// @notice Токен розблоковано. У цій системі не виникає ніколи
    event Unlocked(uint256 tokenId);

    /// @notice Чи заблоковано токен
    function locked(uint256 tokenId) external view returns (bool);
}
