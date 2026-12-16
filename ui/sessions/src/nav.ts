/* Where the app is, as a stack: Back goes to the screen before, whichever it was. */

export type Stack<V> = V[];

/** Open a screen on top of this one. */
export function push<V>(stack: Stack<V>, view: V): Stack<V> {
  return [...stack, view];
}

/** Go back one screen; the first one stays (Back there leaves the app). */
export function pop<V>(stack: Stack<V>): Stack<V> {
  return stack.length > 1 ? stack.slice(0, -1) : stack;
}

/** Swap the screen on top, so Back skips it: a model picker gives way to its chat. */
export function replace<V>(stack: Stack<V>, view: V): Stack<V> {
  return stack.length ? [...stack.slice(0, -1), view] : [view];
}

export function top<V>(stack: Stack<V>): V {
  return stack[stack.length - 1];
}
