/* A conversation is kept at its last message. What a reader opens to read it must not move: whoever
 * opens it asks first for the list to stay where it is. */

import { createContext, useContext } from "react";

export const Hold = createContext<() => void>(() => undefined);

export const useHold = () => useContext(Hold);
