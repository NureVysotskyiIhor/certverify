// SPDX-License-Identifier: MIT
pragma solidity 0.8.28;

import {IERC721} from "@openzeppelin/contracts/token/ERC721/IERC721.sol";
import {IERC5192} from "./IERC5192.sol";

/// @title Сертифікати як непередавані токени
interface ICertificateToken is IERC721, IERC5192 {
    struct Certificate {
        address issuer;
        uint40 issuedAt;
        bool revoked;
        bytes32 scanHash;
    }

    /// @notice Заклад видав сертифікат
    event CertificateIssued(uint256 indexed tokenId, address indexed issuer, address indexed holder, bytes32 scanHash);
    /// @notice Заклад відкликав сертифікат
    event CertificateRevoked(uint256 indexed tokenId, bytes32 reasonHash);

    /// @notice Нульова адреса
    error ZeroAddress();
    /// @notice Заклад не акредитований зараз
    error InstitutionNotAccredited(address institution);
    /// @notice Сертифікат із таким хешем уже видано
    error DuplicateScan(bytes32 scanHash, uint256 tokenId);
    /// @notice Нульовий хеш
    error EmptyHash();
    /// @notice Відкликати може лише заклад, який видав сертифікат
    error NotIssuer(address caller);
    /// @notice Сертифікат уже відкликано
    error AlreadyRevoked(uint256 tokenId);
    /// @notice Сертифікат не можна передати
    error NonTransferable();

    /// @notice Видає сертифікат. Лише акредитований заклад
    /// @param holder Власник сертифіката
    /// @param scanHash SHA-256 файлу сертифіката
    /// @return tokenId Номер сертифіката
    function issue(address holder, bytes32 scanHash) external returns (uint256 tokenId);
    /// @notice Відкликає сертифікат. Лише заклад, який його видав
    /// @param reasonHash Хеш опису причини
    function revoke(uint256 tokenId, bytes32 reasonHash) external;
    /// @notice Дані сертифіката
    function certificateOf(uint256 tokenId) external view returns (Certificate memory);
    /// @notice Номер токена за хешем файлу, 0 – такого файлу немає
    function tokenByScan(bytes32 scanHash) external view returns (uint256);
}
