import { cn } from '@/lib/utils';

import { Translator } from '@/components/i18n';
import { Button } from '@/components/ui/button';

import { useWallet } from '@/hooks/useWallet';

/**
 * «Баланс / 112 кредитов / [Пополнить]»: the one drawing of the balance,
 * in the user menu or at the top of «Лимиты», whichever the app chose.
 *
 * The top-up is a plain button, not a menu item: `DropdownMenuItem asChild`
 * hands its own classes down through the Slot, and tailwind-merge let its
 * `p-0` win over the button's `px-3` -- the label ran edge to edge.
 */
export default function WalletBalance({ onDone }: { onDone: () => void }) {
  const { wallet, label } = useWallet();
  if (!wallet) return null;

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
      {wallet.topup_url ? (
        <Button asChild size="sm" className="shrink-0" data-user-menu-topup="">
          <a
            href={wallet.topup_url}
            target={wallet.topup_target}
            rel="noopener noreferrer"
            onClick={() => onDone()}
          >
            {wallet.topup_label || (
              <Translator path="navigation.user.menu.topup" />
            )}
          </a>
        </Button>
      ) : null}
    </div>
  );
}
