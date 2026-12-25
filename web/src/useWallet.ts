import { BrowserProvider, type JsonRpcSigner } from "ethers";
import { useCallback, useEffect, useState } from "react";
import { SEPOLIA } from "./contracts";

export interface Wallet { address: string; chainId: number; provider: BrowserProvider; signer: JsonRpcSigner }

/** Під'єднання гаманця. Реагує на зміну акаунта й мережі в MetaMask. */
export function useWallet() {
  const [wallet, setWallet] = useState<Wallet | null>(null);

  const refresh = useCallback(async (method: "eth_accounts" | "eth_requestAccounts") => {
    if (!window.ethereum) return;
    const provider = new BrowserProvider(window.ethereum, "any");
    const [address] = (await provider.send(method, [])) as string[];
    if (!address) return setWallet(null);
    const { chainId } = await provider.getNetwork();
    const signer = await provider.getSigner(address);
    setWallet({ address: signer.address, chainId: Number(chainId), provider, signer });
  }, []);

  useEffect(() => {
    const update = () => void refresh("eth_accounts");
    update();
    window.ethereum?.on("accountsChanged", update);
    window.ethereum?.on("chainChanged", update);
    return () => {
      window.ethereum?.removeListener("accountsChanged", update);
      window.ethereum?.removeListener("chainChanged", update);
    };
  }, [refresh]);

  const switchToSepolia = () =>
    window.ethereum!.request({ method: "wallet_switchEthereumChain", params: [{ chainId: `0x${SEPOLIA.toString(16)}` }] });

  return { wallet, connect: () => refresh("eth_requestAccounts"), switchToSepolia };
}
