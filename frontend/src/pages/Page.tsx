import { resolveSidebarDefault } from '@/lib/sidebarState';
import { requiredEnvPresent } from '@/lib/userEnv';
import { useEffect, useRef } from 'react';
import { Navigate } from 'react-router-dom';
import { useRecoilValue } from 'recoil';

import { useConfig, useElementSidebar } from '@chainlit/react-client';

import AccountLayer from '@/components/AccountPage/Layer';
import ChatProfileSwitchListener from '@/components/ChatProfileSwitchListener';
import ElementSideView from '@/components/ElementSideView';
import LeftSidebar from '@/components/LeftSidebar';
import MobileNotice from '@/components/MobileNotice';
import { TaskList } from '@/components/Tasklist';
import ThreadAddressSync from '@/components/ThreadAddressSync';
import ThreadReturnListener from '@/components/ThreadReturnListener';
import { Header } from '@/components/header';
import { ResizablePanel, ResizablePanelGroup } from '@/components/ui/resizable';
import { SidebarInset, SidebarProvider } from '@/components/ui/sidebar';

import { useAccountLayer } from '@/hooks/useAccountLayer';
import { useHasLeftSidebar } from '@/hooks/useHasLeftSidebar';

import { userEnvState } from 'state/user';

type Props = {
  children: JSX.Element;
};

const Page = ({ children }: Props) => {
  const { config } = useConfig();
  const userEnv = useRecoilValue(userEnvState);
  const { state: elementSidebar } = useElementSidebar();
  const hasLeftSidebar = useHasLeftSidebar();
  const { isOpen: layerOpen } = useAccountLayer();

  // Under the account layer the work area stays mounted -- the transcript,
  // its scroll, the composer's draft, the right panel -- but out of reach:
  // no Tab stop, no screen-reader text behind the layer. An attribute React
  // 18 does not know, hence the ref.
  const workArea = useRef<HTMLDivElement>(null);
  useEffect(() => {
    workArea.current?.toggleAttribute('inert', layerOpen);
  }, [layerOpen]);

  if (!requiredEnvPresent(config?.userEnv, userEnv)) {
    return <Navigate to="/env" />;
  }

  const mainContent = (
    <div className="flex flex-col h-full w-full">
      <Header />
      {/* The account opens as a layer over this area (`#account/<section>`),
          the header and the left panel staying where they are. */}
      <div className="relative flex min-h-0 flex-grow">
        <div ref={workArea} className="flex min-h-0 w-full">
          <ResizablePanelGroup
            direction="horizontal"
            className="flex flex-row flex-grow"
          >
            <ResizablePanel
              className="flex flex-col h-full w-full"
              minSize={40}
              defaultSize={50}
            >
              <div className="flex flex-row flex-grow overflow-auto">
                {children}
              </div>
            </ResizablePanel>
            {/* The panel takes the slot only while it is on screen. Hidden
            with its contents intact, it renders nothing and the task list
            has the space back. */}
            {elementSidebar.visible ? (
              <ElementSideView />
            ) : (
              <TaskList isMobile={false} />
            )}
          </ResizablePanelGroup>
        </div>
        <AccountLayer />
      </div>
    </div>
  );

  // `viewport-fit=cover` in index.html is global, so on a notched phone the
  // viewport runs under the sensor housing in every orientation. The composer
  // already compensates for the bottom inset; the left and right ones only bite
  // in landscape, where the housing eats the shell's leading or trailing edge.
  // Both resolve to 0 in portrait and on desktop, so nothing moves there.
  return (
    <SidebarProvider
      className="pl-[env(safe-area-inset-left)] pr-[env(safe-area-inset-right)]"
      // The cookie the provider itself writes on every toggle is the user's
      // last state; the config is only the default for a browser that has
      // never said otherwise.
      defaultOpen={resolveSidebarDefault(
        document.cookie,
        config?.ui?.default_sidebar_state
      )}
    >
      <ChatProfileSwitchListener />
      <MobileNotice />
      <ThreadReturnListener />
      <ThreadAddressSync />
      {hasLeftSidebar ? (
        <>
          <LeftSidebar />
          <SidebarInset className="max-h-svh min-w-0 overflow-clip">
            {mainContent}
          </SidebarInset>
        </>
      ) : (
        // `w-full`, not `w-screen`: 100vw ignores the safe-area padding on the
        // wrapper above and would overhang it by the inset in landscape.
        <div className="h-screen w-full flex overflow-clip">{mainContent}</div>
      )}
    </SidebarProvider>
  );
};

export default Page;
