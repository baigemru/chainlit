import { cn } from '@/lib/utils';

import { Translator } from '@/components/i18n';
import { Button } from '@/components/ui/button';
import { DropdownMenuItem } from '@/components/ui/dropdown-menu';

import { useWallet } from '@/hooks/useWallet';

/**
 * «Баланс / 112 кредитов / [Пополнить]»: the one drawing of the balance,
 * in the user menu or at the top of «Лимиты», whichever the app chose.
 *
 * In a dropdown (`inMenu`) the top-up is a menu item, so the arrow keys
 * reach it like every other row. `DropdownMenuItem asChild` hands the item's
 * classes down through the Slot, where tailwind-merge lets them win over the
 * button's: its `px-2 py-2.5` (or an earlier `p-0`) ran the label edge to
 * edge. So the item is given the button's own box back explicitly. In
 * «Лимиты» and the phone sheet it is a plain button.
 */
export default function WalletBalance({
  onDone,
  inMenu = false
}: {
  onDone: () => void;
  inMenu?: boolean;
}) {
  const { wallet, label } = useWallet();
  if (!wallet) return null;

  const button = wallet.topup_url ? (
    <Button asChild size="sm" className="shrink-0" data-user-menu-topup="">
      <a
        href={wallet.topup_url}
        target={wallet.topup_target}
        rel="noopener noreferrer"
        onClick={() => onDone()}
      >
        {wallet.topup_label || <Translator path="navigation.user.menu.topup" />}
      </a>
    </Button>
  ) : null;
  const topup =
    button && inMenu ? (
      <DropdownMenuItem
        asChild
        className="h-9 cursor-pointer rounded-md px-3 py-0 focus:bg-primary/90 focus:text-primary-foreground"
      >
        {button}
      </DropdownMenuItem>
    ) : (
      button
    );

  return (
    <div
      data-user-menu-wallet=""
      data-tone={label?.tone || 'ok'}
      className="flex items-center gap-3 rounded-md bg-muted/60 px-2.5 py-2"
    >
      <div className="flex min-w-0 flex-1 flex-col">
        <span className="text-xs text-muted-foreground">
          <Translator path="navigation.user.menu.balance" />
        </span>
        <span
          data-user-menu-balance=""
          className={cn(
            'truncate text-base font-semibold',
            label?.tone === 'debt' && 'text-destructive'
          )}
        >
          {label?.label ?? '…'}
        </span>
        {label?.note ? (
          <span className="text-xs text-muted-foreground">{label.note}</span>
        ) : null}
      </div>
      {topup}
    </div>
  );
}
