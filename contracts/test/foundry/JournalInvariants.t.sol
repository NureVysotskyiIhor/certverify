// SPDX-License-Identifier: MIT
pragma solidity 0.8.28;

import {CertificateToken} from "../../src/CertificateToken.sol";
import {InstitutionRegistry} from "../../src/InstitutionRegistry.sol";
import {VerificationJournal} from "../../src/VerificationJournal.sol";
import {ICertificateToken} from "../../src/interfaces/ICertificateToken.sol";
import {IVerificationJournal} from "../../src/interfaces/IVerificationJournal.sol";

/// @dev Частина команд Foundry, які потрібні цим тестам
interface Vm {
    function prank(address sender) external;
    function warp(uint256 timestamp) external;
}

Vm constant vm = Vm(address(uint160(uint256(keccak256("hevm cheat code")))));

/// @title Обробник: випадкові дії від імені випадкових учасників, зокрема й недозволені
/// @dev Недозволені виклики контракт має відхилити, тому їхні помилки перехоплюються
contract Handler {
    InstitutionRegistry public immutable registry;
    CertificateToken public immutable certificates;
    VerificationJournal public immutable journal;
    address[5] public users = [address(0x1001), address(0x1002), address(0x1003), address(0x1004), address(0x1005)];
    uint256 public currentTime = block.timestamp;

    mapping(uint256 tokenId => address holder) public firstHolder;
    mapping(uint256 requestId => IVerificationJournal.State state) public finalState;
    mapping(IVerificationJournal.State state => uint256 count) public reached;
    bool public finalStateChanged;

    constructor(InstitutionRegistry registry_, CertificateToken certificates_, VerificationJournal journal_) {
        (registry, certificates, journal) = (registry_, certificates_, journal_);
    }

    function issue(uint256 who, uint256 to, uint256 seed) external {
        address holder = users[to % 5];
        vm.prank(users[who % 5]);
        try certificates.issue(holder, _hash(seed)) returns (uint256 id) {
            firstHolder[id] = holder;
        } catch {}
    }

    function revoke(uint256 who, uint256 id) external {
        if (id % 4 != 0) return; // рідше за інші дії, інакше майже всі сертифікати були б відкликані
        id %= certificates.certificateCount() + 1; // до prank: він діє лише на один наступний виклик
        vm.prank(users[who % 5]);
        try certificates.revoke(id, 0) {} catch {}
    }

    function transfer(uint256 who, uint256 to, uint256 id) external {
        id %= certificates.certificateCount() + 1;
        vm.prank(users[who % 5]);
        try certificates.transferFrom(users[who % 5], users[to % 5], id) {} catch {}
    }

    function createRequest(uint256 who, uint256 id) external {
        id %= certificates.certificateCount() + 1;
        vm.prank(users[who % 5]);
        try journal.createRequest(id, 0) {} catch {}
    }

    /// @dev Половина викликів – дія, доречна в поточному стані, від правильного учасника; решта – цілком випадкові
    function act(uint256 action, uint256 who, uint256 id, uint256 seed) external {
        uint256 total = journal.requestCount();
        id = id % 10 < total ? total - id % 10 : 0; // лише останні запити, інакше більшість прострочується без дій
        IVerificationJournal.Request memory r = journal.getRequest(id);
        action %= 7;
        address sender = users[who % 5];
        if (who % 2 == 0 && r.tokenId != 0) {
            if (r.state == IVerificationJournal.State.Requested) action = seed % 5 == 0 ? 1 : 0;
            else if (r.state == IVerificationJournal.State.Consented) action = seed % 5 == 0 ? 2 : 3 + seed % 2;
            else if (r.state == IVerificationJournal.State.Analyzing) action = 5;
            if (action < 3) sender = certificates.ownerOf(r.tokenId);
            else if (action < 5) sender = r.employer;
            else if (action == 5) sender = address(0x0AC1E);
        }
        // Половина сканів справжні, половина – випадкові
        bytes32 scan = action == 3 && r.tokenId != 0 ? certificates.certificateOf(r.tokenId).scanHash : _hash(seed);
        vm.prank(sender);
        if (action == 0) try journal.giveConsent(id) {} catch {}
        else if (action == 1) try journal.decline(id) {} catch {}
        else if (action == 2) try journal.withdrawConsent(id) {} catch {}
        else if (action < 5) try journal.submitScan(id, scan) {} catch {}
        else if (action == 5) {
            try journal.submitVerdict(id, (seed >> 8) % 2 == 0, uint16(seed % 10_500), uint32(seed % 3), r.scanHash, _hash(seed)) {} catch {}
        } else try journal.expire(id) {} catch {}
        _track(id);
    }

    function skipTime(uint32 step) external {
        currentTime += step % 5 days;
        vm.warp(currentTime);
    }

    function _track(uint256 id) private {
        IVerificationJournal.State current = journal.getRequest(id).state;
        IVerificationJournal.State known = finalState[id];
        if (known != IVerificationJournal.State.None) {
            if (current != known) finalStateChanged = true;
        } else if (
            current != IVerificationJournal.State.None && current != IVerificationJournal.State.Requested
                && current != IVerificationJournal.State.Consented && current != IVerificationJournal.State.Analyzing
        ) {
            finalState[id] = current;
            ++reached[current];
        }
    }

    function _hash(uint256 seed) private pure returns (bytes32) {
        return bytes32(seed % 1_000); // мало різних значень, щоб траплялися повтори й нульовий хеш
    }
}

contract JournalInvariants {
    InstitutionRegistry private registry;
    CertificateToken private certificates;
    VerificationJournal private journal;
    Handler private handler;
    address[] private targets;

    function setUp() public {
        registry = new InstitutionRegistry(address(this));
        certificates = new CertificateToken(registry, address(this));
        journal = new VerificationJournal(certificates, address(this), address(0x0AC1E));
        journal.registerModel(bytes32(uint256(1)), "v1");
        journal.registerModel(bytes32(uint256(2)), "v2");
        handler = new Handler(registry, certificates, journal);
        registry.accredit(handler.users(0), uint40(block.timestamp + 30 days), 0);
        registry.accredit(handler.users(1), uint40(block.timestamp + 3650 days), 0);
        targets.push(address(handler));
    }

    function targetContracts() public view returns (address[] memory) {
        return targets;
    }

    /// @notice Verified буває лише за збігу хешу, рішення моделі – лише за іншого хешу, з версією моделі та звітом
    function invariant_resultMatchesEvidence() public view {
        for (uint256 id = 1; id <= journal.requestCount(); ++id) {
            IVerificationJournal.Request memory r = journal.getRequest(id);
            bytes32 issued = certificates.certificateOf(r.tokenId).scanHash;
            if (r.state == IVerificationJournal.State.Verified) require(r.scanHash == issued, "verified without match");
            bool decided = r.state == IVerificationJournal.State.Clean || r.state == IVerificationJournal.State.Suspicious;
            if (decided) require(r.scanHash != issued && r.reportHash != 0 && r.scoreBps <= 10_000, "verdict without evidence");
            require(decided == (r.modelVersion != 0), "model version mismatch");
        }
    }

    /// @notice Власник сертифіката не змінюється, один хеш належить одному сертифікату
    function invariant_certificatesStayWithHolder() public view {
        for (uint256 id = 1; id <= certificates.certificateCount(); ++id) {
            require(certificates.ownerOf(id) == handler.firstHolder(id), "holder changed");
            require(certificates.tokenByScan(certificates.certificateOf(id).scanHash) == id, "hash is not unique");
        }
    }

    /// @notice Завершений запит більше не змінюється
    function invariant_finalStatesAreFinal() public view {
        require(!handler.finalStateChanged(), "final state changed");
    }

    /// @notice Хеш, який відрізняється від виданого, ніколи не дає Verified
    function testFuzz_otherHashIsNeverVerified(bytes32 issued, bytes32 submitted) public {
        if (issued == 0 || submitted == 0 || issued == submitted) return;
        (address institution, address holder) = (handler.users(1), handler.users(2));
        vm.prank(institution);
        uint256 tokenId = certificates.issue(holder, issued);
        uint256 id = journal.createRequest(tokenId, 0);
        vm.prank(holder);
        journal.giveConsent(id);
        journal.submitScan(id, submitted);
        require(journal.getRequest(id).state == IVerificationJournal.State.Analyzing, "must go to the model");
    }

    /// @notice Обробник справді доходить до кожного кінцевого стану, інакше інваріанти нічого не перевіряли б
    function test_handlerReachesFinalStates() public {
        uint256 seed = 1;
        for (uint256 i = 0; i < 3_000; ++i) {
            seed = uint256(keccak256(abi.encode(seed)));
            uint256 kind = seed % 10;
            if (kind == 0) handler.issue(seed >> 8, seed >> 16, seed >> 24);
            else if (kind == 1 && i % 5 == 0) handler.revoke(seed >> 8, seed >> 16);
            else if (kind < 4) handler.createRequest(seed >> 8, seed >> 16);
            else if (kind == 4) handler.skipTime(uint32(seed >> 8));
            else handler.act(seed >> 8, seed >> 16, seed >> 24, seed >> 32);
        }
        for (uint256 s = 3; s <= 9; ++s) {
            if (s == 6) continue; // Analyzing – проміжний стан
            require(handler.reached(IVerificationJournal.State(s)) > 0, string.concat("not reached: ", string(abi.encodePacked(uint8(48 + s)))));
        }
    }
}
