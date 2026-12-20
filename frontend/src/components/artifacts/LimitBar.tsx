import { cn } from '@/lib/utils';
import { useTranslation } from 'react-i18next';
import { useNavigate } from 'react-router-dom';

import { useArtifacts } from '@chainlit/react-client';

import { Button } from '@/components/ui/button';

import { useStartNewChat } from '@/hooks/useStartNewChat';

import { isAtLimit } from './LimitCounters';

/**
 * «Поисков 6 из 6 · в этом чате больше не ищем» and the way out of it.
 *
 * The engine's half of the limit (decision 20.12, p. 4): the application
 * says why in a card of its own and offers to go on with what was found;
 * the "new chat" button has to be here, because an application's action
 * runs on the server and cannot start a thread in the browser.
 *
 * The field stays open. Questions about what was found are free and still
 * welcome; only a new search is closed, and the application's `can_add` is
 * what refuses it. No confirmation: the old chat stays in the history with
 * its tree, and this button exists to send the person on.
 *
 * Draws nothing below the limit and nothing when the application set no
 * ceiling on searches.
 */
export default function LimitBar({ className }: { className?: string }) {
  const { state } = useArtifacts();
  const navigate = useNavigate();
  const startNewChat = useStartNewChat(navigate);
  const { t } = useTranslation();

  const searches = state.limits?.searches;
  if (!searches || !isAtLimit(searches)) return null;

  return (
    <div
      id="artifact-limit-bar"
      role="status"
      className={cn(
        'flex min-w-0 items-center gap-2 rounded-lg border border-destructive/40 bg-destructive/5 py-1 pl-3 pr-1 text-xs',
        'max-md:flex-col max-md:items-stretch max-md:gap-1.5 max-md:p-2',
        className
      )}
    >
      <span className="min-w-0 flex-1 tabular-nums">
        {t('artifacts.limit.reached', {
          used: searches.used,
          max: searches.max,
          defaultValue:
            'Searches {{used}} of {{max}} · no more searches in this chat'
        })}
      </span>
      <Button
        type="button"
        size="sm"
        id="artifact-limit-new-chat"
        onClick={startNewChat}
        className="h-7 shrink-0 max-md:h-9 max-md:w-full"
      >
        {t('artifacts.limit.newChat', { defaultValue: 'New chat' })}
      </Button>
    </div>
  );
}
