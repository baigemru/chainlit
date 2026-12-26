import { cn } from '@/lib/utils';
import { MessageContext } from 'contexts/MessageContext';
import { useCallback, useContext, useMemo, useState } from 'react';
import { toast } from 'sonner';

import {
  type ActionVariant,
  ChainlitContext,
  type IAction
} from '@chainlit/react-client';

import Icon from '@/components/Icon';
import { Loader } from '@/components/Loader';
import { Button, type ButtonProps } from '@/components/ui/button';
import {
  Tooltip,
  TooltipContent,
  TooltipProvider,
  TooltipTrigger
} from '@/components/ui/tooltip';

import { useIsMobile } from '@/hooks/use-mobile';
import { useSessionHandle } from '@/hooks/useSessionHandle';

/**
 * A variant is a weight, not a colour: the application says how loudly a
 * button asks to be pressed and the theme decides what that looks like.
 */
const BUTTON_VARIANT: Record<ActionVariant, ButtonProps['variant']> = {
  // Outlined like the rest: a button that looks like text at rest is not
  // known to be one (panda's affordance rules). Quieter than `secondary` by
  // its label colour only.
  default: 'outline',
  primary: 'default',
  secondary: 'outline',
  chip: 'outline'
};

/**
 * Anything the shadcn variant does not already say. `cn` is tailwind-merge,
 * and the class list passed to `Button` wins over the one its variant
 * built -- which is why `primary` adds nothing: a `text-muted-foreground`
 * here would overwrite the `text-primary-foreground` that makes the
 * accented button readable. For the same reason `chip`'s `rounded-full`
 * beats the `rounded-md` of `size="sm"`.
 */
const VARIANT_CLASS: Record<ActionVariant, string> = {
  default: 'text-muted-foreground hover:text-foreground',
  primary: '',
  secondary: '',
  chip: 'h-7 rounded-full px-3 text-xs font-normal text-muted-foreground'
};

interface ActionProps {
  action: IAction;
}

const ActionButton = ({ action }: ActionProps) => {
  const { accepting, askUser } = useContext(MessageContext);
  const isMobile = useIsMobile();
  const apiClient = useContext(ChainlitContext);
  const withSession = useSessionHandle();
  const [isRunning, setIsRunning] = useState(false);

  // The server omits the field at its default and an action built here
  // never names one, so absent is `default`. This is the only reader of
  // `variant`, which is why the default lands here and not in `toAction`.
  const variant: ActionVariant = action.variant ?? 'default';

  const content = useMemo(() => {
    return action.icon
      ? action.label
      : action.label
        ? action.label
        : action.name;
  }, [action]);

  const icon = useMemo(() => {
    if (isRunning) return <Loader />;
    if (action.icon) return <Icon name={action.icon as any} />;
    return null;
  }, [action, isRunning]);

  const handleClick = useCallback(async () => {
    // Unlike the composer, an action button is not gated on `connected`: it
    // is on screen from the frame that created it. The session handle is
    // what says the session is really there -- it arrives with
    // `session.ready` and `clear()` drops it -- so a click before the
    // handshake, or in the gap a New Chat opens, waits for it (spinner on)
    // rather than posting `session_id=undefined` at whatever the server
    // has; no handle in time and the person is told so (`useSessionHandle`).
    try {
      setIsRunning(true);
      await withSession((sessionId) => apiClient.callAction(action, sessionId));
    } catch (err) {
      toast.error(String(err));
    } finally {
      setIsRunning(false);
    }
  }, [action, withSession, apiClient]);

  const isAskingAction = askUser?.spec.type === 'action';
  const ignore = isAskingAction && askUser?.spec.keys?.includes(action.id);

  if (ignore) return null;

  // A chip is a question the user may tap, laid out in its own wrapping
  // row; stretching it across half a phone would make it a button again.
  const stretched = isMobile && variant !== 'chip';

  const button = (
    <Button
      id={action.id}
      onClick={handleClick}
      // The commands are sized by their text (`compact`, the mockup's `.b`),
      // not by shadcn's 36px box: a two-word label floated in it. A chip
      // keeps `sm` under its own classes, which already say all of it.
      size={variant === 'chip' ? 'sm' : 'compact'}
      variant={BUTTON_VARIANT[variant]}
      className={cn(
        VARIANT_CLASS[variant],
        // A long label wraps inside the message width: its end may carry the
        // price, and a clipped one would hide what the click costs.
        variant !== 'chip' &&
          'max-w-full min-w-0 whitespace-normal break-words text-left',
        stretched && 'w-full justify-start',
        // Its work has started: drained of colour, not just dimmed -- an
        // accented button at half opacity still reads as the thing to press.
        action.disabled && 'grayscale'
      )}
      // The turn, not the spinner: a `cl.run_in_background` run lights the
      // spinner and leaves the turn open, and its own buttons ("carry on in
      // the background", the commands under a partial result) are the ones
      // meant to be pressed while it runs. Absent means open.
      disabled={!!action.disabled || accepting === false || isRunning}
    >
      {icon}
      {content}
    </Button>
  );

  if (action.tooltip) {
    return (
      <TooltipProvider delayDuration={100}>
        <Tooltip>
          <TooltipTrigger asChild>{button}</TooltipTrigger>
          <TooltipContent>
            <p>{action.tooltip}</p>
          </TooltipContent>
        </Tooltip>
      </TooltipProvider>
    );
  } else {
    return button;
  }
};

export { ActionButton };
