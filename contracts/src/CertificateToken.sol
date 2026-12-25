// SPDX-License-Identifier: MIT
pragma solidity 0.8.28;

import {AccessControl} from "@openzeppelin/contracts/access/AccessControl.sol";
import {ERC721} from "@openzeppelin/contracts/token/ERC721/ERC721.sol";
import {IERC165} from "@openzeppelin/contracts/utils/introspection/IERC165.sol";
import {Pausable} from "@openzeppelin/contracts/utils/Pausable.sol";
import {ICertificateToken} from "./interfaces/ICertificateToken.sol";
import {IERC5192} from "./interfaces/IERC5192.sol";
import {IInstitutionRegistry} from "./interfaces/IInstitutionRegistry.sol";

/// @title Освітні сертифікати як непередавані токени ERC-721
/// @notice У ланцюгу лише хеш файлу: ні імені, ні оцінки, ні самого файлу
contract CertificateToken is ICertificateToken, ERC721, AccessControl, Pausable {
    /// @notice Роль, яка вмикає і вимикає аварійну зупинку
    bytes32 public constant PAUSER_ROLE = keccak256("PAUSER_ROLE");

    /// @notice Реєстр закладів
    IInstitutionRegistry public immutable registry;
    /// @notice Кількість виданих сертифікатів; номери починаються з 1
    uint256 public certificateCount;
    /// @inheritdoc ICertificateToken
    mapping(bytes32 scanHash => uint256 tokenId) public tokenByScan;

    mapping(uint256 tokenId => Certificate certificate) private _certificates;

    /// @param registry_ Реєстр закладів
    /// @param admin Адміністратор, який також може зупиняти видачу
    constructor(IInstitutionRegistry registry_, address admin) ERC721("Education Certificate", "EDUCERT") {
        if (address(registry_) == address(0) || admin == address(0)) revert ZeroAddress();
        registry = registry_;
        _grantRole(DEFAULT_ADMIN_ROLE, admin);
        _grantRole(PAUSER_ROLE, admin);
    }

    /// @inheritdoc ICertificateToken
    /// @dev Використано _mint, а не _safeMint: другий викликає код отримувача і відкриває повторний вхід
    function issue(address holder, bytes32 scanHash) external whenNotPaused returns (uint256 tokenId) {
        if (!registry.isAccredited(msg.sender)) revert InstitutionNotAccredited(msg.sender);
        if (scanHash == bytes32(0)) revert EmptyHash();
        uint256 existing = tokenByScan[scanHash];
        if (existing != 0) revert DuplicateScan(scanHash, existing);

        tokenId = ++certificateCount;
        tokenByScan[scanHash] = tokenId;
        _certificates[tokenId] = Certificate(msg.sender, uint40(block.timestamp), false, scanHash);
        _mint(holder, tokenId);
        emit Locked(tokenId);
        emit CertificateIssued(tokenId, msg.sender, holder, scanHash);
    }

    /// @inheritdoc ICertificateToken
    /// @dev Доступна і без акредитації, і під час паузи: помилковий сертифікат завжди можна відкликати
    function revoke(uint256 tokenId, bytes32 reasonHash) external {
        Certificate storage certificate = _certificates[tokenId];
        if (certificate.issuer != msg.sender) revert NotIssuer(msg.sender);
        if (certificate.revoked) revert AlreadyRevoked(tokenId);
        certificate.revoked = true;
        emit CertificateRevoked(tokenId, reasonHash);
    }

    /// @notice Вмикає аварійну зупинку видачі
    function pause() external onlyRole(PAUSER_ROLE) {
        _pause();
    }

    /// @notice Вимикає аварійну зупинку
    function unpause() external onlyRole(PAUSER_ROLE) {
        _unpause();
    }

    /// @inheritdoc ICertificateToken
    function certificateOf(uint256 tokenId) external view returns (Certificate memory) {
        _requireOwned(tokenId);
        return _certificates[tokenId];
    }

    /// @inheritdoc IERC5192
    function locked(uint256 tokenId) external view returns (bool) {
        _requireOwned(tokenId);
        return true;
    }

    /// @notice Підтримувані стандарти: ERC-165, ERC-721, ERC-5192, AccessControl
    function supportsInterface(bytes4 interfaceId)
        public
        view
        override(IERC165, ERC721, AccessControl)
        returns (bool)
    {
        return interfaceId == type(IERC5192).interfaceId || super.supportsInterface(interfaceId);
    }

    /// @dev Через цю функцію проходить кожна зміна власника. Дозволено лише створення токена
    function _update(address to, uint256 tokenId, address auth) internal override returns (address) {
        if (_ownerOf(tokenId) != address(0)) revert NonTransferable();
        return super._update(to, tokenId, auth);
    }
}
