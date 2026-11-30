// SPDX-License-Identifier: MIT
pragma solidity ^0.8.20;

contract HoneyBatchRegistry {
    address public immutable owner;
    mapping(bytes32 => bytes32) private batchHashes;
    mapping(bytes32 => uint256) private batchTimestamps;

    event BatchRegistered(
        bytes32 indexed batchReference,
        bytes32 indexed batchHash,
        uint256 timestamp
    );

    error Unauthorized();
    error AlreadyRegistered();
    error InvalidBatchHash();

    constructor() {
        owner = msg.sender;
    }

    function registerBatch(bytes32 batchReference, bytes32 batchHash) external {
        if (msg.sender != owner) revert Unauthorized();
        if (batchHash == bytes32(0)) revert InvalidBatchHash();
        if (batchHashes[batchReference] != bytes32(0)) revert AlreadyRegistered();

        batchHashes[batchReference] = batchHash;
        batchTimestamps[batchReference] = block.timestamp;
        emit BatchRegistered(batchReference, batchHash, batchTimestamps[batchReference]);
    }

    function getBatchHash(bytes32 batchReference) external view returns (bytes32) {
        return batchHashes[batchReference];
    }

    function getBatchTimestamp(bytes32 batchReference) external view returns (uint256) {
        return batchTimestamps[batchReference];
    }
}
