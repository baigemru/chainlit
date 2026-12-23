import {
  type IWalletLabel,
  useApi,
  useAuth,
  useConfig
} from '@chainlit/react-client';

/**
 * The wallet's words, or `undefined` while there are none.
 *
 * Keyed on the user as well as the config: the endpoint is the user's
 * money, and a login page asking for it would only collect a 401.
 */
export function useWallet() {
  const { config } = useConfig();
  const { user } = useAuth();
  const wallet = config?.ui?.wallet;
  const { data, mutate } = useApi<IWalletLabel>(
    wallet && user ? wallet.label_url : null,
    {
      refreshInterval: wallet?.refresh_interval
        ? wallet.refresh_interval * 1000
        : 0
    }
  );
  return {
    wallet,
    label: wallet && user ? data : undefined,
    refresh: () => (wallet && user ? mutate() : undefined)
  };
}
