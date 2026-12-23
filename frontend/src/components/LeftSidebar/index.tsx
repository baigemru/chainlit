import { X } from 'lucide-react';
import { useEffect, useState } from 'react';
import { useLocation, useNavigate } from 'react-router-dom';

import SidebarTrigger from '@/components/header/SidebarTrigger';
import { useTranslation } from '@/components/i18n/Translator';
import { Button } from '@/components/ui/button';
import {
  Sidebar,
  SidebarHeader,
  SidebarRail,
  useSidebar
} from '@/components/ui/sidebar';

import Wordmark from '../Wordmark';
import NewChatButton from '../header/NewChat';
import PanelSettings from './PanelSettings';
import PinnedAccount from './PinnedAccount';
import SearchChats, { HISTORY_HASH } from './Search';
import SidebarCustomize from './SidebarCustomize';
import { ThreadHistory } from './ThreadHistory';

export default function LeftSidebar({
  ...props
}: React.ComponentProps<typeof Sidebar>) {
  const navigate = useNavigate();
  const { setOpenMobile, isMobile } = useSidebar();
  const { t } = useTranslation();
  const { key, hash } = useLocation();
  // «Настроить разделы» swaps the panel's content for the editor, the way the
  // canvas draws it: the panel itself is the settings surface, not a dialog.
  const [customizing, setCustomizing] = useState(false);

  // On a phone the sidebar is a modal sheet, and everything inside it that
  // opens a chat — a thread, a search hit, the delete that walks away from the
  // thread it removed — used to leave the sheet standing over the chat it had
  // just opened. One effect on the navigation covers all of them, including
  // `/thread/a` → `/thread/b`, which no route remount ever caught. The call
  // sites stay ignorant of the sheet; the one that does not navigate at all
  // (a new chat started from `/`) closes it itself, in `NewChat`.
  //
  // Keyed on `key`, not on `pathname`: the router mints a fresh location key
  // for every navigation, a push to the address already shown included, and
  // that case is reachable — `ThreadList` links the row of the thread you are
  // already in to `''`, so on `pathname` a tap on it did nothing whatsoever.
  // A re-render for any other reason leaves the key alone, which is the guard
  // a bare `useEffect` with no deps would lose. The mount run writes `false`
  // over `false` and React bails out of it.
  //
  // No `isMobile` guard: `openMobile` is unread on desktop, so the guard could
  // only ever be wrong.
  //
  // The one navigation that opens it: `#history`, the list of every chat,
  // lives in the panel's search -- on a phone the sheet has to be up for the
  // list to be mounted at all.
  useEffect(() => {
    setOpenMobile(hash === HISTORY_HASH);
  }, [key, hash, setOpenMobile]);

  return (
    <Sidebar {...props} className="border-none">
      {customizing ? (
        <SidebarCustomize onClose={() => setCustomizing(false)} />
      ) : (
        <>
          {/* A new chat is what this panel is opened to start, so it is the one
          thing in the header with a name on it. The trigger that folds the
          panel and the search that reaches into it stay icons: they act on
          the list, they are not the list's purpose. */}
          <SidebarHeader className="gap-1.5 px-2.5 pb-1 pt-3.5">
            <div className="flex h-9 items-center justify-between gap-2 pl-2.5">
              <Wordmark id="sidebar-wordmark" />
              {isMobile ? (
                <Button
                  size="icon"
                  variant="ghost"
                  className="text-muted-foreground"
                  aria-label={t('threadHistory.sidebar.actions.close')}
                  onClick={() => setOpenMobile(false)}
                >
                  <X className="!size-5" />
                </Button>
              ) : (
                <SidebarTrigger />
              )}
            </div>
            <NewChatButton navigate={navigate} wide />
            <SearchChats />
            <PanelSettings />
          </SidebarHeader>
          {/* Outside `ThreadHistory`'s `SidebarContent`, and deliberately: that
          one is the scrolling region, and a pinned destination that scrolls
          away with the chat list is not pinned. Renders nothing at all when
          the application pinned nothing, so a deployment without an account
          page has the header sitting on the history exactly as before. */}
          <PinnedAccount onCustomize={() => setCustomizing(true)} />
          <ThreadHistory />
        </>
      )}
      <SidebarRail />
    </Sidebar>
  );
}
