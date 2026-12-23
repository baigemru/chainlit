import { createContext } from 'react';

/**
 * Whether what is rendered below is a transcript with no session by design
 * (`ReadOnlyThread`). A context of its own, holding one constant: elements
 * read it, and `MessageContext` is rebuilt on every `loading` change --
 * subscribing to that one remounts them at the start and end of each run.
 */
export const ReadOnlyContext = createContext(false);
