/* The theme an app paints with: the person's choice (System, Light or Dark), resolved against the
 * phone's own setting, so "System" follows the phone the moment it switches. Changing the choice
 * repaints at once: every style sheet is built from the palette through `useStyles`, and chat-ui's
 * parts get the same palette through `ChatTheme`.
 *
 * `createTheme` takes the app's two palettes (the shared ones, or its own built on them) and where
 * the choice is kept, if anywhere; without a store the choice is "system" until set, and forgotten. */

import { createContext, useCallback, useContext, useEffect, useMemo, useState, type ReactNode } from "react";
import { useColorScheme } from "react-native";

import { DEFAULT_THEME_CHOICE, parseThemeChoice, resolveScheme, type Palette, type Scheme, type ThemeChoice } from "./palette";
import { ChatTheme } from "./theme";

export type ThemeState<P extends Palette = Palette> = {
  choice: ThemeChoice;
  scheme: Scheme;
  c: P;
  setChoice: (choice: ThemeChoice) => void;
};

/** Where the choice is kept between launches: what `read` gives that is no choice is "system". */
export type ThemeStore = {
  read: () => Promise<unknown>;
  keep: (choice: ThemeChoice) => Promise<unknown>;
};

export type Theme<P extends Palette> = {
  ThemeProvider: (props: { children: ReactNode; initial?: ThemeChoice }) => ReactNode;
  useTheme: () => ThemeState<P>;
  /** A component's style sheet for the active palette, built once per palette. Write
   * `const makeStyles = (c: Palette) => StyleSheet.create({...})` at module level and call
   * `useStyles(makeStyles)` in the component. */
  useStyles: <T>(factory: (c: P) => T) => T;
};

export function createTheme<P extends Palette>(palettes: Record<Scheme, P>, store?: ThemeStore): Theme<P> {
  // Outside a provider (a unit test rendering one component) the app is light.
  const Context = createContext<ThemeState<P>>({ choice: DEFAULT_THEME_CHOICE, scheme: "light", c: palettes.light, setChoice: () => {} });

  function ThemeProvider({ children, initial }: { children: ReactNode; initial?: ThemeChoice }) {
    const system = useColorScheme();
    const [choice, setChoiceState] = useState<ThemeChoice>(initial ?? DEFAULT_THEME_CHOICE);

    useEffect(() => {
      if (!store) return;
      let live = true;
      store
        .read()
        .then((raw) => {
          if (live && raw) setChoiceState(parseThemeChoice(raw));
        })
        .catch(() => {});
      return () => {
        live = false;
      };
    }, []);

    const setChoice = useCallback((next: ThemeChoice) => {
      const chosen = parseThemeChoice(next);
      setChoiceState(chosen);
      if (store) void store.keep(chosen).catch(() => {});
    }, []);

    const value = useMemo<ThemeState<P>>(() => {
      const scheme = resolveScheme(choice, system);
      return { choice, scheme, c: palettes[scheme], setChoice };
    }, [choice, system, setChoice]);

    return (
      <Context.Provider value={value}>
        <ChatTheme colors={value.c}>{children}</ChatTheme>
      </Context.Provider>
    );
  }

  function useTheme(): ThemeState<P> {
    return useContext(Context);
  }

  const built = new WeakMap<(c: P) => unknown, Map<Scheme, unknown>>();
  function useStyles<T>(factory: (c: P) => T): T {
    const { c } = useContext(Context);
    let cache = built.get(factory);
    if (!cache) built.set(factory, (cache = new Map()));
    if (!cache.has(c.scheme)) cache.set(c.scheme, factory(c));
    return cache.get(c.scheme) as T;
  }

  return { ThemeProvider, useTheme, useStyles };
}
