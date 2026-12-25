import { resolve } from "node:path";
import { config as loadEnv } from "dotenv";
import "@nomicfoundation/hardhat-toolbox";
import type { HardhatUserConfig } from "hardhat/config";

loadEnv({ path: resolve(__dirname, "../.env"), quiet: true });
const { SEPOLIA_RPC_URL, SEPOLIA_GAS_PRICE_GWEI, DEPLOYER_PRIVATE_KEY, ETHERSCAN_API_KEY } = process.env;

const config: HardhatUserConfig = {
  solidity: {
    version: "0.8.28",
    settings: { evmVersion: "cancun", optimizer: { enabled: true, runs: 1000 } },
  },
  paths: { sources: "./src" },
  networks: {
    sepolia: {
      url: SEPOLIA_RPC_URL || "https://ethereum-sepolia-rpc.publicnode.com",
      chainId: 11155111,
      gasPrice: Math.round(Number(SEPOLIA_GAS_PRICE_GWEI || "0.05") * 1e9),
      accounts: DEPLOYER_PRIVATE_KEY ? [DEPLOYER_PRIVATE_KEY] : [],
    },
  },
  etherscan: { apiKey: ETHERSCAN_API_KEY ?? "" },
  sourcify: { enabled: false },
};

export default config;
