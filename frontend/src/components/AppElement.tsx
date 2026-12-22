import { useMemo } from 'react';

import type { ICustomElement } from '@chainlit/react-client';

import CustomElement from '@/components/Elements/CustomElement';

/**
 * A runtime element the application placed on a surface of its own -- the
 * welcome screen, a page -- rather than in a message.
 *
 * No step and no session state stand behind it: the element is the file
 * `public/elements/<name>.jsx` and `props` are the surface's, fixed by the
 * engine. What it shows it fetches from the application's own routes; what
 * it does goes through the same scope every element has (`callAction`,
 * `sendUserMessage`, `navigate`).
 */
export default function AppElement({
  id,
  name,
  props
}: {
  id: string;
  name: string;
  props?: Record<string, unknown>;
}) {
  // Stable per surface: a new object every render would read as new props
  // and resync the element's live props on each one.
  const key = JSON.stringify(props ?? {});
  const element = useMemo<ICustomElement>(
    () => ({
      id,
      name,
      type: 'custom',
      display: 'page',
      props: JSON.parse(key)
    }),
    [id, name, key]
  );
  return <CustomElement element={element} />;
}
