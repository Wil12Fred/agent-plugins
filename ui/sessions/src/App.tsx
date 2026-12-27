/* Sessions: pick a model, start a chat, follow the answer, go on.
 * Three views in one file: the server, the chats, one chat. */

import { StatusBar } from "expo-status-bar";
import { Fragment, useCallback, useEffect, useMemo, useRef, useState } from "react";
import {
  ActivityIndicator,
  Alert,
  AppState,
  BackHandler,
  Keyboard,
  Linking,
  FlatList,
  Modal,
  Platform,
  Pressable,
  ScrollView,
  StyleSheet,
  Text,
  TextInput,
  View,
  AccessibilityInfo,
  Switch,
  useWindowDimensions,
  type StyleProp,
  type TextStyle,
} from "react-native";
import { KeyboardAvoidingView, KeyboardProvider } from "react-native-keyboard-controller";
import { SafeAreaProvider, SafeAreaView, useSafeAreaInsets } from "react-native-safe-area-context";

import { voiceApiOf, planLimits, speechParts, spokenSource, answerForm, answerPermission, changeMode, type FormAnswer, filesOf, switchSession, sessionModels, type SessionModels, actOn, listFolders, startSession, startState, renameSession, type Folder, forgetChat, sendState, sendToSession, listMachineSessions, watchSessions, listModels, machineHistory, normalizeBase, send, watchSession, type Activity, type Connection, type MachineSession, type Needs, type Permission, type Inside, listInside, type Said, type SessionAction, type Step } from "./api";
import { patched, actionsFor, closingWords, modeChoices, modeWords, effortWord, offeredFor, shortModel, ago, answerOf, answered, arrived, standing, type Stood, foldersFor, matchesSearch, modelName, newKey, orderedModels, projectName, replyOf, sessionHeading, stepLine, stepsToShow, titleOf, type Chat, type Model, labelOf, findNested, insideLine, runningLine, sessionInLink, needWords, needDetail, nested, withSkill, writtenOf } from "./logic";
import { attachmentsLeft, forgetAttachments, useAttachments, useSendWhenDue } from "chat-ui/src/attachments";
import { useVoice, VoiceBar, VOICE_ENGLISH, type Voice, type VoiceOptions } from "chat-ui/src/voice";
import { draftOf, forgetDrafts, givenBack, keepDraft, useDraft } from "./drafts";
import { FormView } from "./Form";
import { InsidePanel } from "./Inside";
import { ALL, howMany, isActive, labelFor, passes, QUESTIONS, rowsOf, statusOf, toggled, type Filters, type Shown } from "./filters";
import { ConnectorsPanel, FiltersPanel, LimitsPanel, ModelPanel, ModePanel, SkillsPanel } from "./Panels";
import { boxFor, shownFor, type LimitShown, type PlanLimit } from "./limits";
import { pop, push, replace, top } from "./nav";
import { enqueue, first, intoWork, queuedOf as queuedOfSid, forgetQueues, holdFor, pause, queueLine, unqueue, useQueue, useQueueRunner, useQueuesVersion, type Queued } from "./queue";
import { beginsDay, Day, Icon, type IconName, saidAt, Pulse, setMovingLights, useMovingLights, ChatTheme, Composer, Conversation, From, Mine, Notice, Theirs, Working, Standing, contextGauge, type Listening, COMPACT_SLOP, LINE, MOST_SCALE, RADIUS, SPACE, TIGHT_TEXT, TOUCH } from "chat-ui";
import { usePalette, type Palette } from "./palette";
import { readConnection, saveConnection, readMoving, saveMoving } from "./store";

/** What is written for a session that does not exist yet. */
const NEW_SESSION = "new session";

type View_ =
  | { name: "server" }
  | { name: "chats" }
  | { name: "chat"; chat: Chat }
  | { name: "new" }
  | { name: "start" }
  | { name: "session"; session: MachineSession };

const DEFAULT_BASE =
  process.env.EXPO_PUBLIC_SESSIONS_URL ||
  (Platform.OS === "web" && typeof window !== "undefined" ? `http://${window.location.hostname}:8771` : "");

export default function App() {
  return (
    <SafeAreaProvider>
      <KeyboardProvider>
        <ChatTheme colors={usePalette()}>
          <Root />
        </ChatTheme>
      </KeyboardProvider>
    </SafeAreaProvider>
  );
}

function Root() {
  const c = usePalette();
  const styles = useMemo(() => makeStyles(c), [c]);
  const [connection, setConnection] = useState<Connection | null>(null);
  useQueueRunner(connection);
  const [models, setModels] = useState<Model[]>([]);
  const [fallback, setFallback] = useState("");
  const [modelsError, setModelsError] = useState("");
  const [stack, setStack] = useState<View_[]>([{ name: "chats" }]);
  const view = top(stack);
  // However it was opened: a tap, a notification, just started.
  const front = view.name === "session" ? view.session.sid : view.name === "chat" ? view.chat.sid : "";
  if (front) openedHere.add(front);
  const depth = useRef(stack.length);
  depth.current = stack.length;
  const onWeb = Platform.OS === "web" && typeof window !== "undefined";
  /** A screen on top of this one; on the web it is a browser history entry too. */
  const moved = useRef(0);
  /** The second tap of a double tap falls on the screen the first one opened, often on another
   * button in the same place (Back, then Server): no screen changes twice in one double tap. */
  const tappedTwice = () => {
    const now = Date.now();
    const twice = now - moved.current < 300;
    if (!twice) moved.current = now;
    return twice;
  };
  const go = useCallback(
    (next: View_) => {
      if (tappedTwice()) return;
      if (onWeb) window.history.pushState({ sessions: true }, "");
      setStack((now) => push(now, next));
    },
    [onWeb],
  );
  /** One screen back: the browser's own Back on the web, so both stay in step. */
  const leave = useCallback(() => {
    moved.current = Date.now();
    if (onWeb) window.history.back();
    else setStack((now) => pop(now));
  }, [onWeb]);
  /** The same by a tap. What the app closes by itself (an archived session) is never a double tap. */
  const back = useCallback(() => {
    if (!tappedTwice()) leave();
  }, [leave]);
  const home = useCallback(() => setStack([{ name: "chats" }]), []);

  useEffect(() => {
    if (onWeb) {
      const onPop = () => setStack((now) => pop(now));
      window.addEventListener("popstate", onPop);
      return () => window.removeEventListener("popstate", onPop);
    }
    // Android's Back gesture or button: one screen back, and out of the app only from the first.
    // It must answer at once whether it handled Back, so it reads the depth, not a state update.
    const handler = BackHandler.addEventListener("hardwareBackPress", () => {
      if (depth.current <= 1) return false;
      setStack((now) => pop(now));
      return true;
    });
    return () => handler.remove();
  }, [onWeb]);
  /** Bumped after an action changed the machine's sessions: the list reads them again. */
  const [machineVersion, setMachineVersion] = useState(0);
  const [machineNotice, setMachineNotice] = useState("");
  const [ready, setReady] = useState(false);

  useEffect(() => {
    (async () => {
      setMovingLights(await readMoving());
      const kept = await readConnection();
      if (kept?.base && kept.token) setConnection(kept);
      else setStack([{ name: "server" }]);
      setReady(true);
    })();
  }, []);

  // A notification's link opens its session, over the list, whether the app was open or not.
  const [asked, setAsked] = useState<string | null>(null);
  useEffect(() => {
    if (onWeb) return undefined;
    const take = (link?: string | null) => {
      const sid = sessionInLink(link ?? null);
      if (sid) setAsked(sid);
    };
    void Linking.getInitialURL().then(take, () => undefined);
    const listening = Linking.addEventListener("url", ({ url }) => take(url));
    return () => listening.remove();
  }, [onWeb]);
  useEffect(() => {
    if (!asked || !connection) return undefined;
    let live = true;
    const show = (said: string) => {
      setMachineNotice(said);
      setStack([{ name: "chats" }]);
    };
    show("Opening the session that waits for you…");
    listMachineSessions(connection)
      .then(
        ({ sessions }) => {
          if (!live) return;
          const session = findNested<MachineSession>(nested(sessions), asked);
          show(session ? "" : "That session is not open any more.");
          if (session) setStack([{ name: "chats" }, { name: "session", session }]);
        },
        (error) => live && show((error as { message?: string }).message || "Could not read the sessions."),
      )
      .finally(() => live && setAsked(null));
    return () => {
      live = false;
    };
  }, [asked, connection]);

  const loadModels = useCallback(async (using: Connection) => {
    setModelsError("");
    try {
      const found = await listModels(using);
      setModels(found.models);
      setFallback(found.default);
    } catch (error) {
      setModelsError((error as { message?: string }).message || "Could not list the models.");
    }
  }, []);

  useEffect(() => {
    if (connection) loadModels(connection);
  }, [connection, loadModels]);
  // A failure is not kept: it was told while the server restarted (2026-12-24), and stayed on the
  // list after the server answered again. They are asked again until they come, and at once when
  // the app comes back.
  useEffect(() => {
    if (!connection || !modelsError) return undefined;
    const again = () => void loadModels(connection);
    const timer = setInterval(again, MODELS_AGAIN_MS);
    const woken = AppState.addEventListener("change", (now) => now === "active" && again());
    return () => {
      clearInterval(timer);
      woken.remove();
    };
  }, [connection, modelsError, loadModels]);

  if (!ready) {
    return (
      <SafeAreaView style={styles.screen}>
        <ActivityIndicator style={{ marginTop: 40 }} />
      </SafeAreaView>
    );
  }

  return (
    <SafeAreaView style={styles.screen}>
      <StatusBar style="auto" />
      {view.name === "server" || !connection ? (
        <ServerView
          styles={styles}
          initial={connection}
          onSaved={async (saved) => {
            if (saved.base !== connection?.base) {
              forgetDrafts();
              forgetQueues();
              forgetAttachments();
              openedHere.clear();
            }
            await saveConnection(saved);
            setConnection(saved);
            if (stack.length > 1) back();
            else home();
          }}
          onCancel={connection ? back : undefined}
        />
      ) : (
        <>
          {/* The list stays mounted under the other screens: Back finds it as it was left,
              same filters, same scroll, no second read of the machine's sessions. */}
          <View style={{ flex: 1, display: view.name === "chats" ? "flex" : "none" }}>
            <ChatsView
              styles={styles}
              connection={connection}
              visible={view.name === "chats"}
              version={machineVersion}
              notice={machineNotice}
              modelsError={modelsError}
              onSession={(session, title) => {
                setMachineNotice("");
                const { chat, sid, context_tokens: tokens, context_window: window } = session;
                go(chat ? { name: "chat", chat: { ...chat, title, sid, tokens, window } } : { name: "session", session });
              }}
              onNewChat={() => go({ name: "new" })}
              onNewSession={() => go({ name: "start" })}
              onServer={() => go({ name: "server" })}
            />
          </View>
          {view.name === "new" ? (
            <NewChatView
              styles={styles}
              models={orderedModels(models, fallback)}
              fallback={fallback}
              error={modelsError}
              onRetry={() => loadModels(connection)}
              onBack={back}
              onPick={(model) => {
                // Nothing is kept of it until something is said.
                setStack((now) => replace(now, { name: "chat", chat: { key: newKey(), title: "New chat", model } }));
              }}
            />
          ) : view.name === "start" ? (
            <StartSessionView
              styles={styles}
              connection={connection}
              onBack={back}
              onStarted={(session) => {
                setMachineNotice("");
                setMachineVersion((n) => n + 1);
                setStack((now) => replace(now, { name: "session", session }));
              }}
            />
          ) : view.name === "session" ? (
            <MachineSessionView
              key={view.session.sid}
              styles={styles}
              connection={connection}
              session={view.session}
              onBack={back}
              onOpen={(session) => go({ name: "session", session })}
              onRenamed={(name) => {
                setMachineVersion((n) => n + 1);
                // The screen under way shows it too, and keeps it if it is opened again.
                setStack((now) => now.map((v) => (v.name === "session" && v.session.sid === view.session.sid ? { ...v, session: { ...v.session, name } } : v)));
              }}
              onChanged={(said, here) => {
                setMachineNotice(said);
                setMachineVersion((n) => n + 1);
                // Whoever went back while it was being done is there already.
                if (here) leave();
              }}
              onClosed={() => {
                setMachineVersion((n) => n + 1);
                setStack((now) => now.map((v) => (v.name === "session" && v.session.sid === view.session.sid ? { ...v, session: { ...v.session, open: false, status: "closed", needs: null } } : v)));
              }}
              onReopened={() => {
                setMachineVersion((n) => n + 1);
                setStack((now) => now.map((v) => (v.name === "session" && v.session.sid === view.session.sid ? { ...v, session: { ...v.session, open: true, status: "idle" } } : v)));
              }}
            />
          ) : view.name === "chat" ? (
            <ChatView
              key={view.chat.key}
              styles={styles}
              connection={connection}
              opened={view.chat}
              models={models}
              onAnswered={() => setMachineVersion((n) => n + 1)}
              onBack={back}
              onForgotten={() => {
                keepDraft(view.chat.key, "");
                forgetAttachments(view.chat.key);
                leave();
                setMachineNotice("Chat deleted.");
                setMachineVersion((n) => n + 1);
              }}
            />
          ) : null}
        </>
      )}
    </SafeAreaView>
  );
}

type Styles = ReturnType<typeof makeStyles>;

/** How tall the bar over every screen is: what opens under it starts there. */
const HEADER_HEIGHT = 56;
/** The square each button of the bar takes: a thumb's width, the icon in its middle. */
const HEADER_BUTTON = 48;

/** The title stays in the middle: both sides are as wide as the wider one, `buttons` buttons. A right
 * side too wide for that, `rightButtons`, is its own width: the title then gives way, off the middle,
 * rather than to nothing on a phone. */
/** The bar of a screen. Centred title between two sides of a set width; or, `leading`, the title at
 * the start (where a root screen has no Back) and the right side as wide as what it holds, so that the
 * plan's limits fit beside + and ⋮ (UI/UX review and the owner's choice, 2026-12-27). */
function Header({ styles, title, left, right, buttons = 1, rightButtons, leading = false }: { styles: Styles; title: string; left?: React.ReactNode; right?: React.ReactNode; buttons?: number; rightButtons?: number; leading?: boolean }) {
  const side = { width: HEADER_BUTTON * buttons };
  const rightSide = rightButtons ? { width: HEADER_BUTTON * rightButtons } : side;
  return (
    <View style={styles.header}>
      {leading ? null : <View style={[styles.headerSide, side]}>{left}</View>}
      <Text style={[styles.headerTitle, leading && styles.headerTitleLeading]} numberOfLines={1} ellipsizeMode="tail" accessibilityRole="header">
        {title}
      </Text>
      <View style={[styles.headerSide, !leading && rightSide, { justifyContent: "flex-end" }]}>{right}</View>
    </View>
  );
}

/** A button of the bar: a drawn symbol, named for a screen reader by what it does. */
function HeaderButton({ styles, icon, label, onPress, disabled = false, testID }: { styles: Styles; icon: IconName; label: string; onPress: () => void; disabled?: boolean; testID?: string }) {
  return (
    <Pressable style={[styles.headerButton, disabled && { opacity: 0.4 }]} onPress={onPress} disabled={disabled} accessibilityRole="button" accessibilityLabel={label} accessibilityState={{ disabled }} testID={testID}>
      <Icon name={icon} color={styles.link.color} />
    </Pressable>
  );
}

/** How much of its plan's limit the chat's engine has used, beside its menu: the number, said as used,
 * with "wk" or "5h" so that it is not read as the context; its level in its colour, its icon's shape
 * and its words. A reading that has reset is a dash, one only old is dimmed. Nothing when none was
 * read or the server shows none. */
function LimitBadge({ styles, shown, problem, onPress }: { styles: Styles; shown: LimitShown | null; problem: string; onPress: () => void }) {
  if (!shown && !problem) return null;
  const level = shown?.level ?? "unknown";
  const colourOf = (of: string) => (of === "critical" ? styles.error.color : of === "warning" ? styles.warn.color : styles.muted.color);
  const colour = colourOf(level);
  const label = shown ? shown.label : `Plan limit unavailable: ${problem} Double-tap for details.`;
  return (
    <Pressable style={[styles.limit, shown?.stale && { opacity: 0.6 }]} onPress={onPress} accessibilityRole="button" accessibilityLabel={label} testID="header-limit">
      <Icon name={level === "critical" ? "gaugeFull" : "gauge"} size={16} color={colour} />
      <Text style={[styles.limitText, { color: colour }]} numberOfLines={1}>
        {shown
          ? shown.parts.map((part, n) => (
              <Fragment key={part.window}>
                {n > 0 ? <Text style={{ color: styles.muted.color }}>{" · "}</Text> : null}
                <Text style={[{ color: colourOf(part.level) }, part.stale && !shown.stale && { opacity: 0.6 }]}>{part.text}</Text>
              </Fragment>
            ))
          : "—"}
      </Text>
    </Pressable>
  );
}

const ENGINE_WORD: Record<string, string> = { claude: "claude", codex: "chatgpt" };

/** An engine's box in the list: its plan's most used window, the number in its level's colour, the
 * engine's word under it, the box edged in the engine's colour. A tap opens the limits. Nothing when
 * the server shows no limit of it. */
function LimitBox({ styles, engine, box, onPress, inBar = false }: { styles: Styles; engine: "claude" | "codex"; box: ReturnType<typeof boxFor>; onPress: () => void; inBar?: boolean }) {
  if (!box) return null;
  const colour = box.level === "critical" ? styles.error.color : box.level === "warning" ? styles.warn.color : styles.countFigure.color;
  return (
    <Pressable style={[styles.countBox, inBar && styles.barBox, { borderColor: engine === "claude" ? styles.claudeEdge.color : styles.codexEdge.color }, box.stale && { opacity: 0.6 }]} onPress={onPress} hitSlop={inBar ? { top: COMPACT_SLOP, bottom: COMPACT_SLOP } : COMPACT_SLOP} accessibilityRole="button" accessibilityLabel={box.label} testID={`box-${engine}`}>
      <Text style={[styles.countFigure, { color: colour }]} numberOfLines={1} maxFontSizeMultiplier={MOST_SCALE}>{box.figure}</Text>
      <Text style={styles.countWord} numberOfLines={1} maxFontSizeMultiplier={MOST_SCALE}>{ENGINE_WORD[engine]}</Text>
    </Pressable>
  );
}

/** The engines whose plans the list shows, in this order. */
const ENGINES = ["claude", "codex"] as const;

/** The plan's limits on a line of their own over the search, where they go when the letters are too
 * large for the bar: status, not a choice of chats. Centred
 * while they fit and scrolled sideways when more sensors come, never on a second line. Each box is as
 * wide as the others, so the line looks centred whatever its numbers. While the server is first asked
 * a box holds a dash, so nothing moves when it answers; a server that shows none has no line. */
function LimitsLine({ styles, plan, onOpen }: { styles: Styles; plan: ReturnType<typeof usePlanLimits>; onOpen: (engine: "claude" | "codex") => void }) {
  if (!limitsShown(plan)) return null;
  return (
    <ScrollView horizontal showsHorizontalScrollIndicator={false} contentContainerStyle={styles.limitsRow} testID="limits-line">
      <LimitBoxes styles={styles} plan={plan} onOpen={onOpen} />
    </ScrollView>
  );
}

/** Whether there are limits to show: being read for the first time, or some read. */
function limitsShown(plan: ReturnType<typeof usePlanLimits>): boolean {
  return !plan.none && (plan.reading || ENGINES.some((engine) => boxFor(plan.limits, engine, plan.now)));
}

/** The engines' boxes, in the bar or on a line: a dash in each while the server is first asked. */
function LimitBoxes({ styles, plan, onOpen, inBar = false }: { styles: Styles; plan: ReturnType<typeof usePlanLimits>; onOpen: (engine: "claude" | "codex") => void; inBar?: boolean }) {
  return (
    <>
      {ENGINES.map((engine) => {
        const box = boxFor(plan.limits, engine, plan.now);
        return box ? (
          <LimitBox key={engine} styles={styles} engine={engine} box={box} onPress={() => onOpen(engine)} inBar={inBar} />
        ) : plan.reading ? (
          <View key={engine} style={[styles.countBox, inBar && styles.barBox]} accessibilityLabel={`${ENGINE_WORD[engine]} limit, being read`} testID={`box-${engine}-reading`}>
            <Text style={[styles.countFigure, { color: styles.muted.color }]} maxFontSizeMultiplier={MOST_SCALE}>–</Text>
            <Text style={styles.countWord} numberOfLines={1} maxFontSizeMultiplier={MOST_SCALE}>{ENGINE_WORD[engine]}</Text>
          </View>
        ) : null;
      })}
    </>
  );
}

/** The plan's limits as the server last read them, asked again each minute while a chat is open; its
 * clock is the server's, which `at` and `resets_at` are of. A server that shows none is not asked again. */
function usePlanLimits(connection: Connection): { limits: PlanLimit[]; now: number; problem: string; reading: boolean; none: boolean } {
  const [got, setGot] = useState<{ limits: PlanLimit[]; skew: number; problem: string; asked?: boolean; none?: boolean }>({ limits: [], skew: 0, problem: "" });
  const [, setTick] = useState(0);
  useEffect(() => {
    let live = true;
    let off = false;
    const look = () => {
      if (off) return;
      planLimits(connection).then(
        ({ limits, now }) => live && setGot({ limits, skew: now - Date.now() / 1000, problem: "", asked: true }),
        (failed: { code?: string; message?: string }) => {
          off = failed?.code === "not_set";
          // A server that shows none now has none: what it showed before is not kept.
          if (live) setGot((was) => (off ? { limits: [], skew: 0, problem: "", asked: true, none: true } : { ...was, problem: failed?.message || "The limits could not be read.", asked: true }));
        },
      );
    };
    look();
    const timer = setInterval(() => {
      look();
      setTick((n) => n + 1);
    }, 60_000);
    return () => {
      live = false;
      clearInterval(timer);
    };
  }, [connection]);
  return { limits: got.limits, now: Date.now() / 1000 + got.skew, problem: got.problem, reading: !got.asked, none: !!got.none };
}

/** Back one screen: the arrow alone, as on every phone; the gesture and the browser's Back do it too. */
function BackButton({ styles, label = "Back", onPress }: { styles: Styles; label?: string; onPress: () => void }) {
  return <HeaderButton styles={styles} icon="back" label={label} onPress={onPress} testID="header-back" />;
}

function Link({ styles, label, onPress, disabled = false }: { styles: Styles; label: string; onPress: () => void; disabled?: boolean }) {
  return (
    <Pressable onPress={onPress} disabled={disabled} accessibilityRole="button" accessibilityState={{ disabled }} hitSlop={10}>
      <Text style={[styles.link, disabled && { opacity: 0.4 }]}>{label}</Text>
    </Pressable>
  );
}

function ServerView({
  styles,
  initial,
  onSaved,
  onCancel,
}: {
  styles: Styles;
  initial: Connection | null;
  onSaved: (connection: Connection) => void;
  onCancel?: () => void;
}) {
  const [base, setBase] = useState(initial?.base || DEFAULT_BASE);
  const [token, setToken] = useState(initial?.token || "");
  const [problem, setProblem] = useState("");
  const [busy, setBusy] = useState(false);
  const moving = useMovingLights();

  const one = useOneAtATime();
  const test = () => one.run(connectNow);

  async function connectNow() {
    const connection = { base: normalizeBase(base), token: token.trim() };
    setBusy(true);
    setProblem("");
    try {
      await listModels(connection);
      onSaved(connection);
    } catch (error) {
      setProblem((error as { message?: string }).message || "It did not answer.");
    } finally {
      setBusy(false);
    }
  }

  return (
    <View style={{ flex: 1 }}>
      <Header styles={styles} title={onCancel ? "Settings" : "Connect"} left={onCancel ? <BackButton styles={styles} onPress={onCancel} /> : null} />
      <View style={styles.form}>
        <Text style={styles.section}>Connection</Text>
        <Text style={styles.label}>Address</Text>
        <TextInput style={styles.field} value={base} onChangeText={setBase} autoCapitalize="none" autoCorrect={false} placeholder="http://192.168.1.10:8771" placeholderTextColor={styles.muted.color} accessibilityLabel="Address" />
        <Text style={styles.label}>Token</Text>
        <TextInput style={styles.field} value={token} onChangeText={setToken} autoCapitalize="none" autoCorrect={false} secureTextEntry accessibilityLabel="Token" />
        {problem ? <Text style={styles.error}>{problem}</Text> : null}
        <Pressable style={[styles.button, busy && { opacity: 0.6 }]} disabled={busy || !base.trim() || !token.trim()} onPress={test} accessibilityRole="button">
          <Text style={styles.buttonText}>{busy ? "Connecting…" : "Connect"}</Text>
        </Pressable>
        <View style={styles.setting}>
          <View style={{ flex: 1 }}>
            <Text style={styles.text}>Moving lights</Text>
            <Text style={styles.muted}>On what is at work. Off, they stay still.</Text>
          </View>
          <Switch value={moving} onValueChange={(on) => {
            setMovingLights(on);
            void saveMoving(on);
          }} accessibilityLabel="Moving lights" />
        </View>
      </View>
    </View>
  );
}

/** How often the list is read again while it is looked at: reading it costs the server two seconds. */
const LOOK_AGAIN_MS = 30_000;
const MODELS_AGAIN_MS = 10_000;

/** Every session, whoever started it: the ones that wait for a person, then the newest. What is wanted is narrowed behind the filter button; the archived ones are a list of their own, from where they
 * come back. */
/** What waits unsent for a session, in a line; "" when nothing does. */
function draftLine(session: MachineSession): string {
  const key = session.chat?.key ?? session.sid;
  const files = attachmentsLeft(key);
  return draftOf(key).replace(/\s+/g, " ").trim() || (files ? `${files} ${files === 1 ? "file" : "files"}` : "");
}

/** The sessions opened here since the app started: they stay in the list though they are closed. */
const openedHere = new Set<string>();

function ChatsView({
  styles,
  connection,
  visible,
  version,
  notice,
  modelsError,
  onSession,
  onNewChat,
  onNewSession,
  onServer,
}: {
  styles: Styles;
  connection: Connection;
  /** It is the screen in front. */
  visible: boolean;
  version: number;
  notice: string;
  modelsError: string;
  onSession: (session: MachineSession, title: string) => void;
  onNewChat: () => void;
  onNewSession: () => void;
  onServer: () => void;
}) {
  const insets = useSafeAreaInsets();
  const { fontScale } = useWindowDimensions();
  const [shownOnes, setShownOnes] = useState<Shown>("active");
  const archived = shownOnes === "archived";
  const [search, setSearch] = useState("");
  const [filters, setFilters] = useState<Filters>(ALL);
  const [panel, setPanel] = useState<"filters" | "new" | "more" | "limits:claude" | "limits:codex" | null>(null);
  const plan = usePlanLimits(connection);
  // In the bar beside + and ⋮, which saves a line over the search; on that line again when the
  // letters are larger than the boxes may grow, where the title would be cut (UI/UX review, 2026-12-27).
  const limitsInBar = fontScale <= MOST_SCALE;
  const [sessions, setSessions] = useState<MachineSession[] | null>(null);
  const [problem, setProblem] = useState("");
  const [loading, setLoading] = useState(false);

  // Only the newest read may land: an older one answering last (the active list, read again
  // after an archive, while the archived list was asked for) would show the wrong list.
  const latest = useRef(0);
  const load = useCallback(async (quietly = false) => {
    const asked = ++latest.current;
    if (!quietly) setLoading(true);
    setProblem("");
    try {
      const found = await listMachineSessions(connection, archived);
      if (asked !== latest.current) return;
      setSessions(found.sessions);
    } catch (error) {
      if (asked !== latest.current) return;
      setProblem((error as { message?: string }).message || "Could not list the sessions.");
    } finally {
      if (asked === latest.current) setLoading(false);
    }
  }, [connection, archived]);

  useEffect(() => {
    setSessions(null);
  }, [connection, archived]);
  useEffect(() => {
    load();
  }, [load, version]);
  // Every change the server hears comes by itself, whatever screen is in front: the list is as it
  // is when one comes back to it. Only the archived ones are not followed: they do not change.
  const [streaming, setStreaming] = useState(false);
  useEffect(() => {
    if (archived) return undefined;
    const stop = watchSessions(
      connection,
      (event) => {
        if (event.change === "resync" || !event.sid) return void load(true);
        setSessions((now) => (now ? patched(now, event) ?? now : now));
      },
      setStreaming,
    );
    return () => {
      stop();
      setStreaming(false);
    };
  }, [connection, archived, load]);
  // Without the stream, who waits for a person has to show all the same: looked at again while the
  // list is in front; and in any case as soon as one comes back to the app.
  useEffect(() => {
    if (!visible) return undefined;
    const again = () => {
      if (AppState.currentState === "active") void load(true);
    };
    const timer = streaming ? undefined : setInterval(again, LOOK_AGAIN_MS);
    const woken = AppState.addEventListener("change", again);
    return () => {
      clearInterval(timer);
      woken.remove();
    };
  }, [visible, load, streaming]);

  const rows = useMemo(() => rowsOf(nested(sessions || [])), [sessions]);
  const searching = search.trim() !== "";
  useQueuesVersion();
  const stays = (session: MachineSession) => openedHere.has(session.sid) || draftLine(session) !== "" || queueLine(session.sid) !== null;
  // A search looks through them all.
  const looked = searching ? rows : shownOnes === "active" ? rows.filter((row) => isActive(row, stays)) : shownOnes === "closed" ? rows.filter((row) => !isActive(row, stays)) : rows;
  const shown = looked.filter((row) => passes(row, filters) && matchesSearch({ title: row.heading, project: row.project, name: row.under, sid: row.session.sid, engine: row.agent }, search));
  /** Closed ones and active ones that the other filters let through: what the two buttons show. */
  const closed = archived || searching ? 0 : rows.filter((row) => passes(row, filters) && !isActive(row, stays)).length;
  const active = archived || searching ? 0 : rows.filter((row) => passes(row, filters) && isActive(row, stays)).length;
  const chosen = howMany(filters) + (archived ? 1 : 0);
  const narrowed = howMany(filters) > 0 || searching;
  const through = (list: typeof rows) => list.filter((row) => passes(row, filters)).length;
  const other: { to: Shown; label: string } | null = shownOnes === "closed" ? (active ? { to: "active", label: `${active} active` } : null) : shownOnes === "active" && closed ? { to: "closed", label: `${closed} closed` } : null;
  const chatsSaid = `${narrowed ? `${shown.length} of ` : ""}${looked.length} ${archived ? "archived" : shownOnes === "closed" ? "closed chats" : "chats"}`;
  const open = (then: () => void) => {
    setPanel(null);
    then();
  };

  return (
    <View style={{ flex: 1 }}>
      <Header styles={styles} title={archived ? "Archived" : "Chats"} leading right={<>
        {sessions && limitsInBar ? <LimitBoxes styles={styles} plan={plan} onOpen={(engine) => setPanel(`limits:${engine}`)} inBar /> : null}
        <HeaderButton styles={styles} icon="plus" label="New" onPress={() => setPanel("new")} testID="header-new" />
        <HeaderButton styles={styles} icon="more" label="More options" onPress={() => setPanel("more")} testID="header-more" />
      </>} />
      <Modal visible={panel === "new"} transparent animationType="none" onRequestClose={() => setPanel(null)}>
        <Pressable style={{ flex: 1 }} onPress={() => setPanel(null)} accessibilityLabel="Close menu">
          <View style={[styles.menu, { top: insets.top + HEADER_HEIGHT }]} accessibilityRole="menu">
            <Pressable style={styles.menuItem} onPress={() => open(onNewChat)} accessibilityRole="menuitem" accessibilityLabel="New chat">
              <Text style={styles.text}>New chat</Text>
              <Text style={styles.muted}>Just talks. It can't open the server's files.</Text>
            </Pressable>
            <Pressable style={styles.menuItem} onPress={() => open(onNewSession)} accessibilityRole="menuitem" accessibilityLabel="New session on the server">
              <Text style={styles.text}>New session</Text>
              <Text style={styles.muted}>Works in a project's folder on the server.</Text>
            </Pressable>
          </View>
        </Pressable>
      </Modal>
      {/* Pulling the list down reads it again too; a drag cannot be the only way. */}
      <Modal visible={panel === "more"} transparent animationType="none" onRequestClose={() => setPanel(null)}>
        <Pressable style={{ flex: 1 }} onPress={() => setPanel(null)} accessibilityLabel="Close menu">
          <View style={[styles.menu, { top: insets.top + HEADER_HEIGHT }]} accessibilityRole="menu">
            <Pressable style={styles.menuItem} onPress={() => open(() => void load())} accessibilityRole="menuitem" accessibilityLabel="Refresh list">
              <Text style={styles.text}>Refresh</Text>
            </Pressable>
            <Pressable style={styles.menuItem} onPress={() => open(onServer)} accessibilityRole="menuitem" accessibilityLabel="Settings">
              <Text style={styles.text}>Settings</Text>
              <Text style={styles.muted}>The server it connects to, and how it looks.</Text>
            </Pressable>
          </View>
        </Pressable>
      </Modal>
      {panel === "filters" ? <FiltersPanel
          rows={rows}
          listed={looked}
          filters={filters}
          onChange={setFilters}
          shown={shownOnes}
          counts={archived ? (sessions ? { archived: through(rows) } : {}) : { active: through(rows.filter((row) => isActive(row, stays))), closed: through(rows.filter((row) => !isActive(row, stays))), all: through(rows) }}
          count={sessions ? shown.length : undefined}
          onShown={setShownOnes}
          onClose={() => setPanel(null)} /> : null}
      {panel === "limits:claude" || panel === "limits:codex" ? (
        <LimitsPanel limits={plan.limits} now={plan.now} engine={panel.slice(7)} problem={plan.problem} warn={styles.warn.color} onClose={() => setPanel(null)} />
      ) : null}
      {/* What chooses the chats stays over them: only the chats are pulled to be read again. */}
      <View style={{ paddingHorizontal: 16, paddingTop: 16, paddingBottom: 8, gap: 8 }} testID="list-top">
        {notice ? <Text style={styles.notice} numberOfLines={3} ellipsizeMode="tail">{notice}</Text> : null}
        {sessions && !limitsInBar ? <LimitsLine styles={styles} plan={plan} onOpen={(engine) => setPanel(`limits:${engine}`)} /> : null}
        <View style={{ flexDirection: "row", alignItems: "center", gap: 8 }}>
          <TextInput
            style={[styles.field, { flex: 1 }]}
            value={search}
            onChangeText={setSearch}
            placeholder="Search title or project"
            placeholderTextColor={styles.muted.color}
            autoCapitalize="none"
            autoCorrect={false}
            accessibilityLabel="Search"
          />
          <Pressable style={[styles.filter, chosen > 0 && styles.filterOn]} onPress={() => setPanel("filters")} accessibilityRole="button" accessibilityLabel={chosen ? `Filters, ${chosen} on` : "Filters"}>
            {[18, 12, 6].map((width) => (
              <View key={width} style={[styles.filterLine, { width }, chosen > 0 && styles.filterLineOn]} />
            ))}
          </Pressable>
        </View>
        {chosen ? (
          <View style={{ flexDirection: "row", flexWrap: "wrap", gap: 8 }} accessibilityLabel="Filters on">
            {QUESTIONS.flatMap(({ id }) =>
              filters[id].map((value) => (
                <Pressable key={`${id}:${value}`} style={styles.chip} hitSlop={6} onPress={() => setFilters(toggled(filters, id, value))} accessibilityRole="button" accessibilityLabel={`Remove the filter ${labelFor(id, value)}`}>
                  <Text style={[styles.chipText, { flexShrink: 1 }]} numberOfLines={1}>{labelFor(id, value)}</Text>
                  <Icon name="close" size={LINE.label.lineHeight} color={styles.chipText.color} />
                </Pressable>
              )),
            )}
            {archived ? (
              <Pressable style={styles.chip} hitSlop={6} onPress={() => setShownOnes("active")} accessibilityRole="button" accessibilityLabel="Remove the filter Archived">
                <Text style={styles.chipText}>Archived</Text>
                <Icon name="close" size={LINE.label.lineHeight} color={styles.chipText.color} />
              </Pressable>
            ) : null}
          </View>
        ) : null}
        {/* Over the chats, the choice of closed or active, the whole width; the limits went to a line of
            their own over the search (UI/UX review, 2026-12-26). */}
        <View style={styles.countLine}>
          {sessions && !archived && !searching && (closed || active) ? (
            <View style={styles.segments} accessibilityRole="radiogroup" accessibilityLabel="Show">
              {([["closed", closed], ["active", active]] as const).map(([to, n]) => {
                const on = shownOnes === to;
                return (
                  <Pressable key={to} style={({ pressed }) => [styles.segment, on && styles.segmentOn, pressed && { opacity: 0.7 }]} onPress={() => setShownOnes(to)} hitSlop={{ top: COMPACT_SLOP, bottom: COMPACT_SLOP }} accessibilityRole="radio" accessibilityLabel={`${n} ${to}`} accessibilityState={{ checked: on }} aria-checked={on} testID={`shown-${to}`}>
                    <Text style={[styles.segmentText, on && styles.segmentTextOn]} numberOfLines={1} maxFontSizeMultiplier={MOST_SCALE}>{`${n} ${to}`}</Text>
                  </Pressable>
                );
              })}
            </View>
          ) : sessions && (searching || archived) ? (
            <Text style={[styles.muted, styles.countWords]} accessibilityLiveRegion="polite">{chatsSaid}</Text>
          ) : null}
        </View>
      </View>
      <FlatList
        style={{ flex: 1 }}
        testID="chats"
        data={shown}
        keyExtractor={(row) => row.key}
        contentContainerStyle={{ paddingHorizontal: 16, paddingBottom: 16, gap: 8 }}
        refreshing={loading && sessions !== null}
        onRefresh={() => load()}
        keyboardShouldPersistTaps="handled"
        ListHeaderComponent={
          <View style={{ gap: 8 }}>
            {problem ? (
              <View style={{ gap: 4 }}>
                <Text style={styles.error}>{problem}</Text>
                <Link styles={styles} label="Try again" onPress={() => load()} />
              </View>
            ) : null}
            {modelsError ? <Text style={styles.error}>{modelsError}</Text> : null}
          </View>
        }
        ListEmptyComponent={
          sessions === null && !problem ? (
            <ActivityIndicator style={{ marginTop: 24 }} />
          ) : other || narrowed ? (
            <View style={{ alignItems: "center", marginTop: 32, gap: 12 }}>
              <Text style={styles.muted}>{!other ? "Nothing matches." : shownOnes === "closed" ? (narrowed ? "No closed chat matches." : "Nothing closed.") : narrowed ? "No active chat matches." : "Nothing active."}</Text>
              {other ? <Link styles={styles} label={`Show ${other.label}`} onPress={() => setShownOnes(other.to)} /> : null}
              {narrowed ? (
                <Link styles={styles} label="Show all" onPress={() => {
                  setFilters(ALL);
                  setSearch("");
                }} />
              ) : null}
            </View>
          ) : problem ? undefined : (
            <Text style={[styles.muted, { textAlign: "center", marginTop: 32 }]}>{archived ? "Nothing archived." : "No chats yet. Tap + to start one."}</Text>
          )
        }
        renderItem={({ item }) => {
          const { session } = item;
          const status = statusOf(session);
          const draft = draftLine(session);
          const queued = queueLine(session.sid);
          const within = runningLine(session.opened || [], session.running);
          const about = [
            // Most were started by hand: only an application's says whose it is.
            !item.origin ? projectName(item.project) : labelFor("origin", item.origin),
            shortModel(session.model || "", []) || item.agent,
            contextGauge(session.context_tokens, session.context_window)?.text.replace(" tokens", ""),
          ];
          return (
            <Pressable style={styles.row} onPress={() => onSession(session, item.heading)} accessibilityRole="button" accessibilityLabel={[item.heading, session.engine, status, session.needs ? `${needWords(session.needs.kind)}${needDetail(session.needs) ? `: ${needDetail(session.needs)}` : ""}` : "", draft ? "draft" : "", queued?.text ?? "", within].filter(Boolean).join(", ")}>
              <View style={{ flex: 1 }}>
                <View style={{ flexDirection: "row", gap: 10 }}>
                  {session.status === "busy" ? (
                    <View style={[styles.rowLight, { height: 22 * fontScale }]}>
                      <Pulse />
                    </View>
                  ) : null}
                  <Text style={[styles.rowTitle, { flex: 1 }]} numberOfLines={2}>
                    {item.heading}
                  </Text>
                  <Text style={styles.muted}>{ago(item.at)}</Text>
                </View>
                {session.needs ? <Need styles={styles} needs={session.needs} lines={2} /> : null}
                {draft ? (
                  <Text style={styles.muted} numberOfLines={1}>
                    <Text style={styles.draft}>Draft: </Text>
                    {draft}
                  </Text>
                ) : null}
                {queued ? <Text style={queued.failed ? [styles.danger, { fontSize: 14 }] : styles.draft}>{queued.text}</Text> : null}
                {item.under ? (
                  <Text style={styles.muted} numberOfLines={1}>
                    {item.under}
                  </Text>
                ) : null}
                {/* Two texts: with large letters a long line is cut, and how it stands never is. */}
                <View style={{ flexDirection: "row" }}>
                  <Text style={styles.muted}>{status}</Text>
                  <Text style={[styles.muted, { flexShrink: 1 }]} numberOfLines={1}>
                    {["", ...about.filter(Boolean)].join(" · ")}
                  </Text>
                </View>
                {within ? (
                  <Text style={styles.withinText} numberOfLines={1}>
                    {`↳ ${within}`}
                  </Text>
                ) : null}
                {session.doing ? (
                  <Text style={styles.muted} numberOfLines={1}>
                    {`▸ ${session.doing.replace(/\s+/g, " ")}`}
                  </Text>
                ) : null}
              </View>
            </Pressable>
          );
        }}
      />
    </View>
  );
}

/** The session waits for a person: what for, and the words of it when they are known. */
/** What a session asks permission for, and the two answers that are the same in every case. The
 * others ("and don't ask again for …") change from case to case: they are given in its terminal. */
function PermissionView({ styles, asked, busy, problem, onAnswer }: { styles: Styles; asked: Permission; busy: boolean; problem: string; onAnswer: (allow: boolean) => void }) {
  return (
    <View style={{ gap: 8 }} testID="permission">
      <Text style={styles.text}>{asked.tool}</Text>
      {asked.text ? <Text style={styles.asked} selectable>{asked.text}</Text> : null}
      {problem ? <Text style={styles.error} accessibilityLiveRegion="polite">{problem}</Text> : null}
      <View style={{ flexDirection: "row", alignItems: "center", justifyContent: "flex-end", gap: 20 }}>
        <Link styles={styles} label="Deny" onPress={() => onAnswer(false)} disabled={busy} />
        <Pressable style={[styles.button, busy && { opacity: 0.6 }]} disabled={busy} onPress={() => onAnswer(true)} accessibilityRole="button" accessibilityLabel={`Allow once: ${asked.tool}`}>
          <Text style={styles.buttonText}>Allow once</Text>
        </Pressable>
      </View>
    </View>
  );
}

/** What a session waits for: the hand, drawn (an emoji is each maker's own), then its words. */
function Need({ styles, needs, lines }: { styles: Styles; needs: Needs; lines?: number }) {
  return (
    <View style={styles.marked}>
      <Icon name="hand" size={LINE.label.lineHeight + SPACE.xs} color={styles.need.color} />
      <Text style={[styles.need, styles.markedText]} numberOfLines={lines} accessibilityLiveRegion="polite">
        {`${needWords(needs.kind)}${needDetail(needs) ? `: ${needDetail(needs)}` : ""}`}
      </Text>
    </View>
  );
}

/** What went with a message: the file icon, then the names. */
function Went({ names, style, color }: { names: string[]; style: StyleProp<TextStyle>; color: string }) {
  if (!names.length) return null;
  return (
    <View style={{ flexDirection: "row", alignItems: "center", gap: SPACE.xs }}>
      <Icon name="file" size={LINE.label.lineHeight} color={color} />
      <Text style={[style, { flexShrink: 1 }]}>{names.join(", ")}</Text>
    </View>
  );
}

/** One action at a time. The state is for what is drawn; the ref decides, because two taps can
 * come before the first has been drawn. */
function useOneAtATime() {
  const held = useRef(false);
  const [busy, setBusy] = useState(false);
  const run = useCallback(async (action: () => Promise<void>) => {
    if (held.current) return;
    held.current = true;
    setBusy(true);
    try {
      await action();
    } finally {
      held.current = false;
      setBusy(false);
    }
  }, []);
  return { busy, run };
}

/** Over everything under the header while something is done that the rest must wait for. */
function Blocking({ styles, text }: { styles: Styles; text: string }) {
  return (
    <View style={styles.blocking} accessibilityLiveRegion="assertive" accessibilityViewIsModal accessibilityLabel={text}>
      <View style={styles.blockingCard}>
        <ActivityIndicator />
        <Text style={styles.text}>{text}</Text>
      </View>
    </View>
  );
}

/** What a session of `engine` in `cwd` can run on; nothing until a folder is known or while the
 * server has not said. */
function useSessionModels(connection: Connection, engine: string, cwd: string): SessionModels {
  const [offer, setOffer] = useState<SessionModels>(NO_MODELS);
  useEffect(() => {
    setOffer(NO_MODELS);
    if (!cwd) return undefined;
    let live = true;
    sessionModels(connection, engine, cwd).then((found) => live && setOffer(found), () => {});
    return () => {
      live = false;
    };
  }, [connection, engine, cwd]);
  return offer;
}
const NO_MODELS: SessionModels = { default: "", models: [] };

/** How long the app reads a session for the answer: past the server's own 960 s. */
const REPLY_LIMIT_MS = 17 * 60_000;
/** A session is told what to do: what was heard is shown to check before it goes, and a pause to
 * think is not the end of the turn. */
const VOICE_OPTIONS: VoiceOptions = { endSilenceMs: 1500, checkByDefault: true };

/** A new session on the server: which program, in which of the folders it trusts, and what to do. */
function StartSessionView({ styles, connection, onBack, onStarted }: { styles: Styles; connection: Connection; onBack: () => void; onStarted: (session: MachineSession) => void }) {
  const [folders, setFolders] = useState<Folder[] | null>(null);
  const [engine, setEngine] = useState<"claude" | "codex">("claude");
  const [search, setSearch] = useState("");
  const [cwd, setCwd] = useState("");
  const [text, setText] = useDraft(NEW_SESSION);
  const [waited, setWaited] = useState<number | null>(null);
  const [problem, setProblem] = useState("");
  const files = useAttachments(filesOf(connection), NEW_SESSION);
  const [model, setModel] = useState("");
  const [panel, setPanel] = useState<"skills" | "connectors" | "model" | null>(null);
  const offer = useSessionModels(connection, engine, cwd);
  /** Which one answers is said, chosen or not. */
  const [effort, setEffort] = useState("");
  const efforts = offeredFor(model || offer.default, offer.models)?.efforts || [];
  const thinks = effort || offer.default_effort || "";
  const modelLine = model || offer.default ? shortModel(model || offer.default, offer.models) : "Default model";
  const alive = useRef(true);
  useEffect(() => {
    alive.current = true;
    return () => {
      alive.current = false;
    };
  }, []);

  const load = useCallback(async () => {
    setProblem("");
    try {
      setFolders((await listFolders(connection)).folders);
    } catch (error) {
      setProblem((error as { message?: string }).message || "Could not read the folders.");
    }
  }, [connection]);
  useEffect(() => {
    load();
  }, [load]);

  const one = useOneAtATime();
  const start = (written = text) => one.run(() => startNow(written));

  async function startNow(written: string) {
    const asked = written.trim();
    if (!(asked || files.ids.length) || !cwd || waited !== null) return;
    setProblem("");
    setWaited(0);
    const began = Date.now();
    const name = files.names[0];
    let giveBack = () => {};
    try {
      const { id } = await startSession(connection, { engine, cwd, text: asked, files: files.ids, ...(model ? { model } : {}), ...(effort ? { effort } : {}) });
      // The server has it: whoever leaves now does not find it waiting to be sent again.
      keepDraft(NEW_SESSION, "");
      giveBack = files.take();
      while (alive.current && Date.now() - began < REPLY_LIMIT_MS) {
        await new Promise((resolve) => setTimeout(resolve, 2000));
        if (!alive.current) return;
        setWaited(Math.round((Date.now() - began) / 1000));
        const now = await startState(connection, id);
        if (!alive.current) return;
        if (now.state === "done" && now.sid) {
          return onStarted({ engine, sid: now.sid, short: now.sid.slice(0, 8), name: null, status: "idle", open: engine === "claude", title: titleOf(asked || name || "Files"), project: cwd, model: model || null, updated_at: Date.now() / 1000, parent: null });
        }
        if (now.state !== "sending") throw { message: now.result || "It did not start." };
      }
    } catch (error) {
      keepDraft(NEW_SESSION, written);
      giveBack();
      if (alive.current) setProblem((error as { message?: string }).message || "It did not start.");
    } finally {
      if (alive.current) setWaited(null);
    }
  }

  useSendWhenDue(files.due, start);

  const offered = foldersFor(folders || [], engine, search);
  return (
    <KeyboardAvoidingView style={{ flex: 1 }} behavior="padding">
      <Header styles={styles} title="New session" left={<BackButton styles={styles} onPress={onBack} />} />
      <View style={styles.tabs} accessibilityRole="tablist">
        {(["claude", "codex"] as const).map((one) => (
          <Pressable
            key={one}
            style={[styles.tab, engine === one && styles.tabOn]}
            disabled={waited !== null}
            onPress={() => {
              setEngine(one);
              setCwd("");
              setModel("");
              setEffort("");
            }}
            accessibilityRole="tab"
            accessibilityState={{ selected: engine === one }}
          >
            <Text style={[styles.tabText, engine === one && styles.tabTextOn]}>{one === "claude" ? "Claude Code" : "Codex"}</Text>
          </Pressable>
        ))}
      </View>
      {problem ? <Text style={[styles.error, { marginHorizontal: 16, marginTop: 12 }]}>{problem}</Text> : null}
      {cwd ? (
        <View style={{ flex: 1, padding: 16, gap: 8 }}>
          <Pressable style={styles.row} onPress={() => setCwd("")} disabled={waited !== null} accessibilityRole="button" accessibilityLabel={`Change folder, now ${cwd}`}>
            <View style={{ flex: 1 }}>
              <Text style={styles.rowTitle}>{projectName(cwd)}</Text>
              <Text style={styles.muted}>{cwd}</Text>
            </View>
            <Text style={styles.link}>Change</Text>
          </Pressable>
          <Text style={styles.muted}>
            {engine === "claude" ? "It opens in a terminal on the server (tmux) and can work in this folder." : "Codex works in this folder and answers once; it may take minutes."}
          </Text>
          {waited === null ? null : <Text style={styles.muted}>{`Starting… ${waited}s`}</Text>}
        </View>
      ) : (
        <>
          <TextInput
            style={[styles.field, { marginHorizontal: 16, marginTop: 12 }]}
            value={search}
            onChangeText={setSearch}
            placeholder="Search folders"
            placeholderTextColor={styles.muted.color}
            autoCapitalize="none"
            autoCorrect={false}
            accessibilityLabel="Search folders"
          />
          <FlatList
            data={offered}
            keyExtractor={(folder) => folder.path}
            keyboardShouldPersistTaps="handled"
            contentContainerStyle={{ padding: 16, gap: 8 }}
            ListHeaderComponent={folders ? <Text style={styles.muted}>{`${offered.length} ${offered.length === 1 ? "folder" : "folders"} ${engine === "claude" ? "Claude Code" : "Codex"} trusts`}</Text> : undefined}
            ListEmptyComponent={folders ? undefined : problem ? <Link styles={styles} label="Try again" onPress={() => load()} /> : <ActivityIndicator style={{ marginTop: 24 }} />}
            renderItem={({ item }) => (
              <Pressable style={styles.row} onPress={() => setCwd(item.path)} accessibilityRole="button" accessibilityLabel={item.path}>
                <View style={{ flex: 1 }}>
                  <Text style={styles.rowTitle}>{projectName(item.path)}</Text>
                  <Text style={styles.muted} numberOfLines={2}>
                    {item.path}
                  </Text>
                </View>
              </Pressable>
            )}
          />
        </>
      )}
      {files.problem ? <Text style={[styles.error, { marginHorizontal: 16 }]}>{files.problem}</Text> : null}
      {panel === "skills" ? (
        <SkillsPanel connection={connection} engine={engine} cwd={cwd} onClose={() => setPanel(null)} onPick={(skill, all) => {
          setPanel(null);
          setText((now) => withSkill(now, skill.call, all.map((one) => one.call)));
        }} />
      ) : panel === "connectors" ? (
        <ConnectorsPanel connection={connection} engine={engine} cwd={cwd} onClose={() => setPanel(null)} />
      ) : panel === "model" ? (
        <ModelPanel models={offer.models} unchosen={offer.default ? `Default: ${labelOf(offer.default, offer.models)}` : "Default"} chosen={model} note="The model this session starts with." onClose={() => setPanel(null)} onPick={(id) => {
          setModel(id);
          if (effort && !offeredFor(id || offer.default, offer.models)?.efforts?.includes(effort)) setEffort("");
          setPanel(null);
        }} efforts={efforts} effort={thinks} onEffort={(one) => {
          setEffort(one);
          setPanel(null);
        }} />
      ) : null}
      {cwd ? (
        <Composer
          roomy
          model={{ label: modelLine, detail: efforts.length ? effortWord(thinks) : "", ...(offer.models.length ? { onPress: () => setPanel("model") } : {}) }}
          value={text}
          onChange={setText}
          onSend={start}
          label="First message"
          placeholder="What should it do?"
          sendLabel="Start"
          editable={waited === null}
          blocked={waited !== null}
          attached={files.attached}
          onRemove={files.remove}
          onRetry={files.retry}
          onRecord={files.record}
          recording={files.recording}
          actions={[
            ...files.actions,
            { label: "Skill", icon: "skill", apart: true, onPress: () => setPanel("skills") },
            { label: "Connectors", icon: "connectors", onPress: () => setPanel("connectors") },
          ]}
        />
      ) : null}
    </KeyboardAvoidingView>
  );
}

const DOING_LABEL: Record<SessionAction, string> = { compact: "Compacting… it may take minutes; you can go back", close: "Closing the session…", open: "Opening it in a terminal…", archive: "Archiving…", unarchive: "Bringing it back…", delete: "Deleting…" };
const ACTION_LABEL: Record<SessionAction, string> = { compact: "Compact", close: "Close session", open: "Open in terminal", archive: "Archive", unarchive: "Unarchive", delete: "Delete" };

/** What a session that waits on a menu of its own is told: Claude Code says only that one is open, never
 * what it is, and the terminal may show nothing (measured on a phone, 2026-12-25: nothing on its screen,
 * every message queued behind it). */
const DIALOG_OPEN = "It asks nothing. Claude Code says so even when its terminal shows no menu: press Esc in that terminal on the server. What you write here waits until it closes.";

/** Yes or no before a write that cannot be undone; the browser's own dialog on the web. */
function confirmed(question: string, detail: string, yes: string): Promise<boolean> {
  if (Platform.OS === "web") return Promise.resolve(typeof window !== "undefined" && window.confirm(`${question}\n\n${detail}`));
  return new Promise((answer) =>
    // The title is cut to two lines on Android: the session's own words go in the body.
    Alert.alert(question, detail, [
      { text: "Cancel", style: "cancel", onPress: () => answer(false) },
      { text: yes, style: "destructive", onPress: () => answer(true) },
    ], { cancelable: true, onDismiss: () => answer(false) }),
  );
}

function MenuItem({ styles, label, spoken, danger = false, onPress }: { styles: Styles; label: string; spoken?: string; danger?: boolean; onPress: () => void }) {
  return (
    <Pressable style={styles.menuItem} onPress={onPress} accessibilityRole="menuitem" accessibilityLabel={spoken || (label.endsWith(" session") ? label : `${label} session`)}>
      <Text style={danger ? [styles.danger, { fontSize: 16 }] : styles.text}>{label}</Text>
    </Pressable>
  );
}

/** Files taken off the box with a queued message, given back to it if the message is taken back. */
const givenBackFiles = new Map<string, () => void>();
/** Where the session's history stood when each was put in line: what came after is looked in. */
const queuedStood = new Map<string, Stood>();
const queuedIdOfLast = (sid: string) => queuedOfSid(sid).at(-1)?.id;
const queuedCount = (sid: string) => queuedOfSid(sid).length;

/** A message of the person's that has not gone yet: drawn apart from those that went, with what can
 * be done with it. The first may be sent now, which stops the work first; any is taken back to the box. */
function QueuedBubble({ styles, item, place, now, onNow, onInto, onRemove }: { styles: Styles; item: Queued; place: string; now: string; onNow: () => void; onInto?: () => void; onRemove: () => void }) {
  const failed = item.state === "failed";
  const label = failed ? `Not sent: ${item.why}` : item.state === "sending" ? "Sending…" : place ? `Queued · ${place}` : "Queued";
  return (
    <View style={[styles.queued, failed && styles.queuedFailed]} accessibilityLiveRegion={failed ? "polite" : undefined} testID="queued">
      <Text style={styles.text} selectable accessibilityLabel={`${failed ? "Message not sent" : `Queued message${place ? ` ${place}` : ""}`}: ${item.text}`}>{item.text}</Text>
      <Went names={item.names} style={styles.muted} color={styles.muted.color} />
      <Text style={[failed ? styles.danger : styles.muted, { fontSize: 13 }]}>{label}</Text>
      {item.state === "sending" ? null : (
        <View style={styles.queuedActions}>
          {onInto ? (
            <Pressable onPress={onInto} hitSlop={12} accessibilityRole="button" accessibilityLabel="Send this message now, into the work under way, which goes on">
              <Text style={styles.link}>Send now</Text>
            </Pressable>
          ) : null}
          {now ? (
            <Pressable onPress={onNow} disabled={now === "Stopping…"} hitSlop={12} accessibilityRole="button" accessibilityLabel={now === "Stop & send" ? "Stop the current work and send this message now" : now === "Retry" ? "Send this message again" : now}>
              <Text style={styles.link}>{now}</Text>
            </Pressable>
          ) : null}
          <Pressable onPress={onRemove} hitSlop={12} accessibilityRole="button" accessibilityLabel="Remove queued message, return it to the input">
            <Text style={[styles.muted, { fontSize: 16, fontWeight: "600" }]}>Remove</Text>
          </Pressable>
        </View>
      )}
    </View>
  );
}

/** What was said in one session on the machine, oldest first, what can be done with it, and
 * a reply: typed into it when it is open in a terminal, resumed when it is closed. */
function MachineSessionView({
  styles,
  connection,
  session,
  onBack,
  onOpen,
  onRenamed,
  onChanged,
  onClosed,
  onReopened,
}: {
  styles: Styles;
  connection: Connection;
  session: MachineSession;
  onBack: () => void;
  /** One of the sessions it opened; Back returns here. */
  onOpen: (session: MachineSession) => void;
  onRenamed: (name: string) => void;
  onChanged: (said: string, here: boolean) => void;
  /** Its program ended; it is still looked at, and can be written to. */
  onClosed: () => void;
  /** It is in a terminal on the server again. */
  onReopened: () => void;
}) {
  const [messages, setMessages] = useState<Said[] | null>(null);
  const [problem, setProblem] = useState("");
  const [loading, setLoading] = useState(false);
  const [doing, setDoing] = useState<SessionAction | null>(null);
  const [result, setResult] = useState("");
  /** The new name while it is being typed; null: it is not being renamed. */
  const [naming, setNaming] = useState<string | null>(null);
  const [saving, setSaving] = useState(false);
  const [typed, setTyped] = useDraft(session.sid);
  const [pending, setPending] = useState<string | null>(null);
  const [pendingFiles, setPendingFiles] = useState<string[]>([]);
  /** When it was sent, by this device. Never put among the messages: their times, all of the
   * server's clock, are compared to know what is new. */
  const [pendingAt, setPendingAt] = useState("");
  /** What the session answered to the last send, from the server, while its history does not have
   * it yet: drawn among the messages, never over them. */
  const [given, setGiven] = useState<{ asked: string; answer: string; at: string; stood: Stood } | null>(null);
  const [waited, setWaited] = useState(0);
  const [activity, setActivity] = useState<Activity | null>(null);
  const files = useAttachments(filesOf(connection), session.sid);
  const queue = useQueue(session.sid);
  /** Voice mode: spoken turns in the place of the composer, each answer read aloud. */
  const [voiceOn, setVoiceOn] = useState(false);
  const voiceApi = useMemo(() => voiceApiOf(connection), [connection]);
  const voiceNow = useRef<Voice | null>(null);
  const voice = useVoice({
    api: voiceApi,
    options: VOICE_OPTIONS,
    texts: VOICE_ENGLISH,
    announce: (text) => AccessibilityInfo.announceForAccessibility(text),
    send: async (text) => {
      // At work, a spoken turn would wait in line while the loop listened again: it is refused.
      if (working) throw new Error("It is at work: wait for it, or stop it.");
      const answer = await sendReply(text, true);
      if (answer) voiceNow.current?.loop.answer(answer, true);
    },
  });
  voiceNow.current = voice;
  /** In line, less those the session has already taken: a message given to it is in its history
   * before the server says the send is over (an open one says so with the answer), and was drawn
   * twice meanwhile, once sent and once "Sending…". */
  const waiting = queue.items.filter((item) => !(item.state === "sending" && arrived(messages || [], queuedStood.get(item.id) ?? { count: 0, at: "" }, item.text)));
  /** The model the next messages go on with; "": its own. */
  const [model, setModel] = useState("");
  const offer = useSessionModels(connection, session.engine, session.project || "");
  const [effort, setEffort] = useState("");
  const [switching, setSwitching] = useState(false);
  const modelNow = model || session.model || "";
  const modelShown = modelNow ? shortModel(modelNow, offer.models) : offer.models.length ? "Model" : "";
  const efforts = offeredFor(modelNow, offer.models)?.efforts || [];
  const thinks = effort || session.effort || "";
  const [panel, setPanel] = useState<"skills" | "connectors" | "model" | "mode" | "running" | "inside" | "limits" | null>(null);
  const plan = usePlanLimits(connection);
  const planShown = shownFor(plan.limits, session.engine, plan.now);
  /** The turn there was when a reply was sent: its steps are not the reply's. */
  const stood = useRef<Stood>({ count: 0, at: "" });
  const turnBefore = useRef("");
  /** Counts what was sent from here: each shows the end again. */
  const [sent, setSent] = useState(0);
  const alive = useRef(true);
  useEffect(() => () => {
    alive.current = false;
  }, []);

  const load = useCallback(async () => {
    setLoading(true);
    setProblem("");
    try {
      setMessages((await machineHistory(connection, session.sid)).messages);
    } catch (error) {
      setProblem((error as { message?: string }).message || "Could not read the session.");
    } finally {
      setLoading(false);
    }
  }, [connection, session.sid]);

  useEffect(() => {
    load();
  }, [load]);

  const archived = session.status === "archived";
  useEffect(() => {
    if (archived) return undefined;
    return watchSession(connection, session.sid, setActivity);
  }, [archived, connection, session.sid]);

  /** As it is now, else as the list said. */
  const needs = (activity?.needs !== undefined ? activity.needs : session.needs) || null;

  const mode = activity?.mode || null;
  const [changing, setChanging] = useState(false);
  const putIn = (to: string) =>
    one.run(async () => {
      setPanel(null);
      if (!mode || to === mode.now) return;
      const was = modeWords(mode.now).name;
      if (modeChoices(mode).oneWay && !(await confirmed(`Leave ${was}?`, `The session goes to ${modeWords(to).name}. It was started in ${was}, and it cannot be put back in it from here.`, "Change"))) return;
      setProblem("");
      setResult("");
      setChanging(true);
      try {
        const answer = await changeMode(connection, session.sid, to);
        if (!alive.current) return;
        setActivity((was) => (was?.mode ? { ...was, mode: { ...was.mode, now: answer.mode } } : was));
        setResult(`Permission: ${modeWords(answer.mode).name}.`);
      } catch (error) {
        if (alive.current) setProblem((error as { message?: string }).message || "The permission was not changed.");
      } finally {
        if (alive.current) setChanging(false);
      }
    });

  /** The form answered from here: gone at once, before the session has said so. */
  const [formDone, setFormDone] = useState("");
  const [formProblem, setFormProblem] = useState({ id: "", text: "", half: false });
  const [answering, setAnswering] = useState(false);
  const form = needs?.open && needs.form?.questions.length && needs.form.id !== formDone && !(formProblem.half && formProblem.id === needs.form.id) ? needs.form : null;
  /** Typed into its terminal and not finished there: sending it again would type over it. */
  const halfDone = Boolean(formProblem.half && needs?.form && needs.form.id === formProblem.id);
  /** The call allowed or refused from here: gone at once, before the session has said so. */
  const [permDone, setPermDone] = useState("");
  const [permProblem, setPermProblem] = useState({ id: "", text: "" });
  const asked = needs?.open && needs.permission && needs.permission.id !== permDone ? needs.permission : null;
  const answerPerm = (id: string, allow: boolean) =>
    one.run(async () => {
      setPermProblem({ id: "", text: "" });
      setResult("");
      try {
        const answer = await answerPermission(connection, session.sid, id, allow);
        if (!alive.current) return;
        setPermDone(id);
        setResult(answer.result || (allow ? "Allowed, this once." : "Refused. Tell it what to do instead."));
      } catch (error) {
        if (alive.current) setPermProblem({ id, text: (error as { message?: string }).message || "It was not answered." });
      }
    });
  const answerIt = (id: string, answers: FormAnswer[]) =>
    one.run(async () => {
      setAnswering(true);
      setFormProblem({ id: "", text: "", half: false });
      setResult("");
      try {
        const answer = await answerForm(connection, session.sid, id, answers);
        if (!alive.current) return;
        setFormDone(id);
        // What was recorded may differ from what was chosen: its words say so.
        setResult(answer.result || "Answered.");
      } catch (error) {
        if (!alive.current) return;
        const { code, message } = error as { code?: string; message?: string };
        setFormProblem({ id, text: message || "It was not answered.", half: code === "half_answered" });
      } finally {
        if (alive.current) setAnswering(false);
      }
    });

  // A turn that began has its question in the history, and one that ended its answer.
  const running = activity?.running ?? false;
  /** As it is now, for what an await finds when it comes back. */
  const runningNow = useRef(running);
  runningNow.current = running;
  const wasRunning = useRef(false);
  useEffect(() => {
    if (wasRunning.current !== running) load();
    if (wasRunning.current && !running) AccessibilityInfo.announceForAccessibility("Finished");
    wasRunning.current = running;
  }, [running, load]);
  /** As it is now, not as the list had it when it was opened. */
  const status = activity === null || archived ? session.status : running ? "busy" : session.status === "busy" || (session.status === "waiting" && !needs) ? "idle" : session.status;
  const fresh = activity !== null && (running || (pending !== null && activity.since !== turnBefore.current));
  const { shown, earlier } = stepsToShow(fresh ? activity.steps : [], messages || []);

  /** Send, then read the history until the answer is there: a closed session is resumed and
   * may take minutes; an open one has it typed in and answers in its terminal. */
  async function sendReply(written: string, loud = false): Promise<string | null> {
    const text = written.trim();
    if (!(text || files.ids.length) || pending !== null) return null;
    const extra = { ...(files.ids.length ? { files: files.ids } : {}), ...(model && !session.open ? { model } : {}), ...(effort && !session.open ? { effort } : {}) };
    const giveBack = files.take();
    const undo = () => {
      setTyped((now) => givenBack(text, now));
      giveBack();
    };
    const before = standing(messages || []);
    stood.current = before;
    turnBefore.current = activity?.since ?? "";
    setSent((now) => now + 1);
    setTyped("");
    setProblem("");
    setResult("");
    setPending(text);
    setGiven(null);
    setPendingFiles(files.names);
    setPendingAt(new Date().toISOString());
    setWaited(0);
    const started = Date.now();
    stopped.current = false;
    try {
      await sendToSession(connection, session.sid, text, extra);
      const deadline = started + REPLY_LIMIT_MS;
      while (alive.current && Date.now() < deadline) {
        await new Promise((resolve) => setTimeout(resolve, 3000));
        if (!alive.current) return null;
        setWaited(Math.round((Date.now() - started) / 1000));
        const [state, history] = await Promise.all([
          sendState(connection, session.sid),
          machineHistory(connection, session.sid).then((h) => h.messages).catch(() => null),
        ]);
        if (history) setMessages(history);
        if (history && answered(history, before)) return answerOf(history, before);
        // Nothing to give back: it was sent, and whoever stopped it knows.
        if (stopped.current && state.state !== "sending") return null;
        if (state.state === "failed") {
          setProblem(state.result || "The message did not get through.");
          undo();
          if (loud) throw new Error(state.result || "The message did not get through.");
          return null;
        }
        if (state.state === "done") {
          // Delivered. An open session may still be at work in its terminal: what it said so
          // far is shown, and the rest comes with Refresh, rather than reading on for minutes.
          const last = await machineHistory(connection, session.sid).then((h) => h.messages).catch(() => null);
          if (!alive.current) return null;
          if (last) setMessages(last);
          // What it answered is only drawn among the messages: the notice is over the list and
          // does not scroll, and a whole answer there covered the chat. Idle, the server's words
          // are the answer to this message, until its history has it; at work still, they may be
          // the answer to an earlier turn, and the answer comes with the history.
          if (!(last && answered(last, before))) {
            if (state.result && !runningNow.current) {
              setGiven({ asked: text, answer: state.result, at: new Date().toISOString(), stood: before });
              return state.result;
            }
            setResult("Sent. The answer will show below.");
            return null;
          }
          return answerOf(last, before);
        }
      }
      if (alive.current) setResult("No answer yet: it is still working.");
    } catch (error) {
      setProblem((error as { message?: string }).message || "The message did not get through.");
      undo();
      if (loud) throw error;
    } finally {
      if (alive.current) setPending(null);
    }
    return null;
  }

  /** Besides everything else that is under way: a reply is, while its answer is being written. */
  const [stopping, setStopping] = useState(false);
  const stopped = useRef(false);
  async function halt() {
    if (stopping) return;
    setStopping(true);
    setProblem("");
    setResult("");
    try {
      await actOn(connection, session.sid, "stop");
      stopped.current = true;
      // Whoever stops it may want to think again: what is queued waits to be let go.
      pause(session.sid, true);
      if (alive.current) setResult("Stopped.");
    } catch (error) {
      if (alive.current) setProblem((error as { message?: string }).message || "It was not stopped.");
    } finally {
      if (alive.current) setStopping(false);
    }
  }

  const one = useOneAtATime();
  const run = (action: SessionAction) => one.run(() => act(action));
  // The line waits while this screen gives a message itself and follows its answer.
  useEffect(() => {
    holdFor(session.sid, pending !== null);
    return () => holdFor(session.sid, false);
  }, [session.sid, pending]);
  /** At work, or something from here is on its way: what is written now waits its turn. */
  // A prompt open on its screen (a permission, a question) would take a message as its answer.
  const working = running || pending !== null || queue.items.length > 0 || Boolean(needs?.open);
  /** At work and asking nothing, with nothing of this screen's on its way: what is written goes into
   * the work under way at once, as it does typed in the terminal (Claude Code takes it at its next
   * step, Codex into the turn). Over a prompt it would be the answer, so then it waits in line. */
  const intoNow = running && pending === null && !needs?.open && !queue.paused;
  const reply = (written = typed) => {
    const text = written.trim();
    if (!working) return void one.run(async () => void (await sendReply(written)));
    if (!(text || files.ids.length)) return;
    const extra = { ...(model && !session.open ? { model } : {}), ...(effort && !session.open ? { effort } : {}) };
    const item = { text, files: files.ids, names: files.names, extra };
    const giveBack = files.take();
    enqueue(session.sid, item);
    const id = queuedIdOfLast(session.sid);
    if (id) {
      givenBackFiles.set(id, giveBack);
      queuedStood.set(id, standing(messages || []));
      if (intoNow) intoWork(session.sid, id);
    }
    setTyped("");
    setSent((now) => now + 1);
    const waiting = queuedCount(session.sid);
    AccessibilityInfo.announceForAccessibility(intoNow ? "Sent into the work" : waiting > 1 ? `Queued, ${waiting} waiting` : "Queued");
  };
  /** Out of the line, and back in the box: written again from there, or dropped. */
  const takeBack = (item: Queued) => {
    if (!unqueue(session.sid, item.id)) return;
    setTyped((now) => givenBack(item.text, now));
    givenBackFiles.get(item.id)?.();
    givenBackFiles.delete(item.id);
  };
  /** The work is stopped, and this one goes first. */
  const sendNow = async (item: Queued) => {
    if (running || pending !== null) await halt();
    if (stopped.current || !(running || pending !== null)) first(session.sid, item.id);
  };
  const rename = () => one.run(saveName);

  async function act(action: SessionAction) {
    const title = session.name || session.title || session.short;
    // An open one is closed first, which ends what runs in its terminal: that is asked too.
    const close = session.open === true && (action === "delete" || action === "archive");
    const also = close ? " It is open in a terminal on the server, which will be closed." : "";
    if (action === "delete" && !(await confirmed("Delete this session for good?", `"${title}" and its transcript go too.${also}`, "Delete"))) return;
    if (action === "archive" && close && !(await confirmed("Archive this session?", `"${title}".${also}`, "Archive"))) return;
    if (action === "close") {
      if (!(await confirmed("Close this session?", closingWords(title, mode?.now || "", Boolean(needs?.open)), "Close session"))) return;
      // It may have begun a turn while that was being read.
      if (wasRunning.current) return setProblem("It is at work again, so it was not closed.");
    }
    setDoing(action);
    setResult("");
    setProblem("");
    try {
      const answer = await actOn(connection, session.sid, action, close);
      if (action === "close") {
        // What its program offered went with it.
        setActivity((was) => (was ? { ...was, mode: null, needs: null } : was));
        const said = "Closed. Your next message resumes it.";
        setResult(said);
        AccessibilityInfo.announceForAccessibility(said);
        onClosed();
      } else if (action === "open") {
        const said = answer.result ? `Opened: ${answer.result}.` : "Opened in a terminal on the server.";
        setResult(said);
        AccessibilityInfo.announceForAccessibility(said);
        onReopened();
        load();
      } else if (action === "compact") {
        setResult(answer.result || "Compacted.");
        load();
      } else {
        if (action === "delete") {
          keepDraft(session.sid, "");
          forgetAttachments(session.sid);
        }
        // Out of this list either way: back to it, which reads the machine again and says what happened.
        onChanged(answer.result || `${ACTION_LABEL[action]}: done.`, alive.current);
      }
    } catch (error) {
      setProblem((error as { message?: string }).message || (action === "close" ? "It was not closed." : action === "open" ? "It was not opened." : `${ACTION_LABEL[action]} did not work.`));
    } finally {
      setDoing(null);
    }
  }

  /** An open session is told at once, in its own program; a closed one with its next message. */
  const switchTo = (to: { model?: string; effort?: string }) =>
    one.run(async () => {
      setPanel(null);
      setProblem("");
      setResult("");
      const keep = () => {
        if (to.model !== undefined) {
          setModel(to.model);
          if (effort && !offeredFor(to.model || session.model || "", offer.models)?.efforts?.includes(effort)) setEffort("");
        }
        if (to.effort !== undefined) setEffort(to.effort);
      };
      if (!session.open) return keep();
      setSwitching(true);
      try {
        const answer = await switchSession(connection, session.sid, to);
        if (!alive.current) return;
        keep();
        if (answer.result) setResult(answer.result);
      } catch (error) {
        if (alive.current) setProblem((error as { message?: string }).message || "It was not changed.");
      } finally {
        if (alive.current) setSwitching(false);
      }
    });

  useSendWhenDue(files.due, reply);

  const [inside, setInside] = useState<Inside[] | null>(null);
  const [insideProblem, setInsideProblem] = useState("");
  const spying = panel === "inside" || panel === "running";
  // A command left in the background goes on after the turn: the line must say when it ends.
  const goesOn = (inside || []).some((row) => row.state === "running");
  // Read when a turn begins or ends, and again while one is under way or they are being looked at.
  useEffect(() => {
    let live = true;
    const look = () =>
      listInside(connection, session.sid).then(
        (found) => {
          if (!live) return;
          setInside(found.inside);
          setInsideProblem("");
        },
        (error) => live && setInsideProblem((error as { message?: string }).message || "Could not read what runs inside."),
      );
    void look();
    const timer = running || spying || goesOn ? setInterval(look, spying ? 4000 : 15_000) : undefined;
    return () => {
      live = false;
      clearInterval(timer);
    };
  }, [connection, session.sid, running, spying, goesOn]);
  // Codex lists a subagent as a session too: it is looked at as what it is.
  const opened = (session.opened || []).filter((one) => !(inside || []).some((row) => row.id === one.sid));
  const within = insideLine(opened, inside || []);

  const drawn = useDrawn(styles, connection);
  const listen = useListening(connection);
  const canReply = !archived;
  const insets = useSafeAreaInsets();
  const [menu, setMenu] = useState(false);
  /** Out of the way first: what follows may ask something of its own. */
  const choose = (then: () => void) => {
    setMenu(false);
    then();
  };
  const { heading } = sessionHeading(session);

  async function saveName() {
    const name = (naming || "").replace(/\s+/g, " ").trim();
    if (!name || saving) return;
    setSaving(true);
    setResult("");
    setProblem("");
    try {
      const answer = await renameSession(connection, session.sid, name);
      setNaming(null);
      setResult(answer.result || "Renamed.");
      onRenamed(answer.name);
    } catch (error) {
      setProblem((error as { message?: string }).message || "It was not renamed.");
    } finally {
      setSaving(false);
    }
  }

  return (
    <Conversation
      // It fills the screen under the status bar: nothing to measure, and the measure can be wrong.
      keyboardOffset={0}
      at={`${messages?.length ?? -1}:${pending ?? ""}`}
      sent={sent}
      follow
      onRefresh={load}
      head={<>
      <Header styles={styles} title={heading} buttons={(planShown?.parts.length ?? 0) > 1 ? 1 : planShown || plan.problem ? 2.5 : 1} rightButtons={(planShown?.parts.length ?? 0) > 1 ? 3.75 : undefined}
        left={<BackButton styles={styles} label="Back to chats" onPress={onBack} />}
        right={<>
          <LimitBadge styles={styles} shown={planShown} problem={plan.problem} onPress={() => setPanel("limits")} />
          <HeaderButton styles={styles} icon="more" label="Session options" onPress={() => setMenu(true)} disabled={one.busy} testID="header-more" />
        </>}
      />
      <View style={{ paddingHorizontal: 16, paddingVertical: 8 }}>
        <Standing
          model={model && !session.open ? `next: ${labelOf(model, offer.models)}` : shortModel(modelNow, offer.models) || session.engine}
          place={projectName(session.project)}
          state={status}
          tokens={activity?.held?.tokens ?? session.context_tokens}
          window={activity?.held?.window ?? session.context_window}
        />
        {within ? (
          <Pressable style={styles.within} onPress={() => setPanel("running")} accessibilityRole="button" accessibilityLabel={within}>
            <Text style={styles.withinText} numberOfLines={1}>{`↳ ${within}`}</Text>
            <Text style={styles.link}>›</Text>
          </Pressable>
        ) : null}
      </View>
      <Modal visible={menu} transparent animationType="none" onRequestClose={() => setMenu(false)}>
        <Pressable style={{ flex: 1 }} onPress={() => setMenu(false)} accessibilityLabel="Close menu">
          <View style={[styles.menu, { top: insets.top + HEADER_HEIGHT }]} accessibilityRole="menu">
            {/* Pulling up at the end does it too; a drag cannot be the only way. */}
            <MenuItem styles={styles} label="Refresh" onPress={() => choose(load)} />
            <MenuItem styles={styles} label="Agents and commands" onPress={() => choose(() => setPanel("inside"))} />
            {status === "busy" ? (
              <Text style={[styles.muted, { padding: 14 }]}>At work: wait for it to finish to act on it.</Text>
            ) : (
              <>
                {archived ? null : <MenuItem styles={styles} label="Rename" onPress={() => choose(() => setNaming(heading))} />}
                {actionsFor({ ...session, status }).map((action) => (
                  <MenuItem key={action} styles={styles} label={ACTION_LABEL[action]} spoken={action === "open" ? "Open this session in a terminal on the server" : undefined} danger={action === "delete"} onPress={() => choose(() => run(action))} />
                ))}
              </>
            )}
          </View>
        </Pressable>
      </Modal>
      {naming !== null ? (
        <View style={styles.naming}>
          <TextInput
            style={[styles.field, { flex: 1 }]}
            value={naming}
            onChangeText={setNaming}
            onSubmitEditing={rename}
            maxLength={100}
            autoFocus
            selectTextOnFocus
            editable={!saving}
            accessibilityLabel="New name"
          />
          <Pressable style={[styles.button, (!naming.trim() || saving) && { opacity: 0.5 }]} disabled={!naming.trim() || saving} onPress={rename} accessibilityRole="button" accessibilityLabel="Save name">
            <Text style={styles.buttonText}>{saving ? "Saving…" : "Save"}</Text>
          </Pressable>
          <Link styles={styles} label="Cancel" onPress={() => setNaming(null)} disabled={saving} />
        </View>
      ) : null}
      {/* Over the list, and it does not scroll: a few lines at most, whatever the server said. */}
      {result ? <Text style={[styles.notice, { marginHorizontal: 16 }]} numberOfLines={3} ellipsizeMode="tail" accessibilityLiveRegion="polite">{result}</Text> : null}
      {problem ? <Text style={[styles.error, { margin: 16 }]}>{problem}</Text> : null}
      </>}
      items={messages || []}
      empty={loading ? <ActivityIndicator style={{ marginTop: 24 }} /> : messages ? <Text style={[styles.muted, { textAlign: "center", marginTop: 32 }]}>Nothing said yet.</Text> : undefined}
      render={drawn}
      before={dayOver(messages || [])}
      tail={
          pending !== null || running || queue.items.length || (given && !answered(messages || [], given.stood)) ? (
            <View style={{ gap: 10 }}>
              {given && pending === null && !answered(messages || [], given.stood) ? (
                <>
                  {arrived(messages || [], given.stood, given.asked) ? null : <Mine text={given.asked} time={saidAt(pendingAt, "mine")} />}
                  <Theirs text={given.answer} time={saidAt(given.at, "theirs")} tools listen={listen} />
                </>
              ) : null}
              {pending === null || arrived(messages || [], stood.current, pending) ? null : (
                <>
                  {beginsDay(messages || [], pendingAt) ? <Day at={pendingAt} /> : null}
                  <Mine text={pending} time={saidAt(pendingAt, "mine")}><Went names={pendingFiles} style={styles.sent} color={styles.sent.color} /></Mine>
                </>
              )}
              {pending !== null || running ? (
                <Working
                  line={pending !== null ? `Working… ${waited}s` : "Working…"}
                  earlier={earlier}
                  steps={shown.map((step, index) => ({ key: `${step.at}-${index}`, text: step.kind === "text" ? step.text : stepLine(step), words: step.kind === "text", state: step.state }))}
                />
              ) : null}
              {/* After the work: they go when it is done, in this order. */}
              {waiting.map((item, index) => (
                <QueuedBubble
                  key={item.id}
                  styles={styles}
                  item={item}
                  place={waiting.length > 1 ? `${index + 1} of ${waiting.length}` : ""}
                  now={index === 0 ? (item.state === "failed" ? "Retry" : running || pending !== null ? (stopping ? "Stopping…" : "Stop & send") : queue.paused ? "Send now" : "") : ""}
                  onNow={() => void sendNow(item)}
                  // Into the work, while it works and nothing it asks is open: the session takes it
                  // as it goes on, which is not what Stop & send does.
                  onInto={index === 0 && running && pending === null && !stopping && !needs?.open && item.state === "waiting" ? () => intoWork(session.sid, item.id) : undefined}
                  onRemove={() => takeBack(item)}
                />
              ))}
              {queue.paused ? (
                <View style={styles.paused}>
                  <Text style={[styles.muted, { flex: 1 }]}>Queue paused: it was stopped.</Text>
                  <Link styles={styles} label="Resume" onPress={() => pause(session.sid, false)} />
                </View>
              ) : null}
            </View>
          ) : undefined
      }
    >
      {files.problem ? <Text style={[styles.error, { marginHorizontal: 16 }]}>{files.problem}</Text> : null}
      {panel === "skills" ? (
        <SkillsPanel connection={connection} engine={session.engine} cwd={session.project || "/"} onClose={() => setPanel(null)} onPick={(skill, all) => {
          setPanel(null);
          setTyped((now) => withSkill(now, skill.call, all.map((one) => one.call)));
        }} />
      ) : panel === "connectors" ? (
        <ConnectorsPanel connection={connection} engine={session.engine} cwd={session.project || "/"} onClose={() => setPanel(null)} />
      ) : panel === "limits" ? (
        <LimitsPanel limits={plan.limits} now={plan.now} engine={session.engine} problem={plan.problem} warn={styles.warn.color} onClose={() => setPanel(null)} />
      ) : panel === "mode" && mode ? (
        <ModePanel now={mode.now} offered={mode.offered} why={mode.why} onPick={(to) => void putIn(to)} onClose={() => setPanel(null)} />
      ) : panel === "inside" || panel === "running" ? (
        <InsidePanel all={panel === "inside"} connection={connection} sid={session.sid} rows={inside} sessions={opened} problem={insideProblem} onClose={() => setPanel(null)} onSession={(one) => {
          setPanel(null);
          onOpen(one);
        }} />
      ) : panel === "model" ? (
        <ModelPanel
          models={session.open ? offer.models.filter((one) => one.efforts?.length) : offer.models}
          unchosen={session.open ? "" : session.model ? `As it is: ${shortModel(session.model, offer.models)}` : "As it is"}
          chosen={session.open ? offeredFor(modelNow, offer.models)?.id || "" : model}
          note={session.open ? "It changes now, in the session open on the server. What new sessions start with does not change." : "From your next message on, until you leave this screen."}
          onClose={() => setPanel(null)}
          onPick={(id) => void switchTo({ model: id })}
          efforts={efforts}
          effort={thinks}
          onEffort={(one) => void switchTo({ effort: one })}
        />
      ) : null}
      {needs && !(needs.form && needs.form.id === formDone) && !(needs.permission && needs.permission.id === permDone) ? (
        <View style={styles.needs}>
          <Need styles={styles} needs={form ? { ...needs, text: "" } : needs} />
          {asked ? (
            <PermissionView styles={styles} asked={asked} busy={one.busy} problem={permProblem.id === asked.id ? permProblem.text : ""} onAnswer={(allow) => void answerPerm(asked.id, allow)} />
          ) : form ? (
            <FormView key={form.id} form={form} sending={answering} problem={formProblem.id === form.id ? formProblem.text : ""} onSend={(answers) => void answerIt(form.id, answers)} />
          ) : halfDone ? (
            <Text style={styles.error} accessibilityLiveRegion="polite">{formProblem.text}</Text>
          ) : needs.open ? <Text style={styles.muted}>{needs.kind === "dialog" ? DIALOG_OPEN : "Answer it on the server, in its terminal. What you write here waits until it is answered."}</Text> : null}
        </View>
      ) : null}
      {canReply && voiceOn ? (
        <VoiceBar
          voice={voice}
          who={session.engine === "codex" ? "Codex" : "Claude"}
          onEnd={(draft) => {
            setVoiceOn(false);
            if (draft) setTyped((now) => givenBack(draft, now));
          }}
        />
      ) : canReply ? (
        <Composer
          model={modelShown ? { label: modelShown, detail: efforts.length ? effortWord(thinks) : "", ...(!offer.models.length || status === "busy" ? {} : { onPress: () => setPanel("model") }) } : undefined}
          value={typed}
          onChange={setTyped}
          // What was written is gone: the keyboard goes with it, and the answer has the screen.
          onSend={(written) => {
            Keyboard.dismiss();
            reply(written);
          }}
          onStop={running && !stopping ? () => void halt() : undefined}
          stopName="Stop the current work"
          queues
          sendName={working && !intoNow ? "Queue message" : undefined}
          // It keeps its height while some wait: shrinking as it loses the keyboard, it would move
          // the queued ones from under the finger that taps them, and the tap would be lost.
          roomy={queue.items.length > 0}
          label="Reply"
          // One line at any letter size: a longer one wrapped, and the field cut its second line.
          placeholder={waiting.length && !intoNow ? `Add to queue (${waiting.length})` : working && !intoNow ? "Reply (queued)" : "Reply"}
          editable={!(one.busy && pending === null)}
          // An open prompt does not stop writing: what is written waits in line until it is answered.
          blocked={one.busy && pending === null}
          attached={files.attached}
          onRemove={files.remove}
          onRetry={files.retry}
          onRecord={files.record}
          recording={files.recording}
          actions={[
            ...files.actions,
            { label: "Skill", icon: "skill", apart: true, onPress: () => setPanel("skills") },
            ...(session.project ? [{ label: "Connectors", icon: "connectors" as const, onPress: () => setPanel("connectors"), ...(status === "busy" ? { disabled: true, detail: "When it finishes" } : {}) }] : []),
            ...(mode?.now ? [{ label: "Permission", icon: "permission" as const, detail: modeWords(mode.now).name, onPress: () => setPanel("mode") }] : []),
            {
              label: "Voice mode",
              icon: "voice",
              apart: true,
              onPress: () => {
                Keyboard.dismiss();
                setVoiceOn(true);
                voice.loop.on();
              },
            },
          ]}
        />
      ) : null}
      {doing !== null || saving || switching || changing ? <Blocking styles={styles} text={changing ? "Changing the permission…" : switching ? "Changing it in the session…" : saving ? "Saving the name…" : DOING_LABEL[doing as SessionAction]} /> : null}
    </Conversation>
  );
}

function NewChatView({
  styles,
  models,
  fallback,
  error,
  onRetry,
  onBack,
  onPick,
}: {
  styles: Styles;
  models: Model[];
  fallback: string;
  error: string;
  onRetry: () => void;
  onBack: () => void;
  onPick: (model: string) => void;
}) {
  return (
    <View style={{ flex: 1 }}>
      <Header styles={styles} title="Choose a model" left={<BackButton styles={styles} onPress={onBack} />} />
      {error ? (
        <View style={{ margin: 16, gap: 8 }}>
          <Text style={styles.error}>{error}</Text>
          <Link styles={styles} label="Try again" onPress={onRetry} />
        </View>
      ) : null}
      {!error && !models.length ? <ActivityIndicator style={{ marginTop: 24 }} /> : null}
      <ScrollView contentContainerStyle={{ padding: 16, gap: 8 }}>
        <Text style={styles.muted}>A chat only talks, and sees what you attach. To work in a folder, start a session on the server instead.</Text>
        {models.map((model) => (
          <Pressable
            key={model.id}
            style={[styles.row, !model.available && { opacity: 0.5 }]}
            disabled={!model.available}
            onPress={() => onPick(model.id)}
            accessibilityRole="button"
            accessibilityLabel={model.label || model.id}
          >
            <View style={{ flex: 1 }}>
              <Text style={styles.rowTitle}>
                {model.label || model.id}
                {model.id === fallback ? "  ·  default" : ""}
              </Text>
              <Text style={styles.muted}>
                {model.engine}
                {model.context_window ? ` · ${Math.round(model.context_window / 1000)}k context` : ""}
                {!model.available && model.reason ? ` · ${model.reason}` : ""}
              </Text>
            </View>
          </Pressable>
        ))}
      </ScrollView>
    </View>
  );
}

/** The day, over the first message said in it. */
const dayOver = (said: Said[]) => (item: Said, index: number) => (item.at && beginsDay(said.slice(0, index), item.at) ? <Day at={item.at} /> : null);

/** What the person wrote, and under it what went with it: the files' names when sent from here,
 * and how many pictures when they were pasted somewhere else, which have no name. */
function Wrote({ styles, content, at, images = 0, files = [] }: { styles: Styles; content: string; at?: string; images?: number; files?: string[] }) {
  const wrote = writtenOf(content);
  const pictures = images ? `${images} ${images === 1 ? "picture" : "pictures"}` : "";
  const went = [...wrote.files, ...files, ...(pictures ? [pictures] : [])];
  return <Mine text={wrote.text} time={saidAt(at, "mine")}><Went names={went} style={styles.sent} color={styles.sent.color} /></Mine>;
}

/** An answer heard: read in parts by the server's voice. */
function useListening(connection: Connection): Listening {
  return useMemo(() => ({ parts: async (text: string) => (await speechParts(connection, text)).parts, source: (id: string) => spokenSource(connection, id) }), [connection]);
}

/** How each thing said is drawn, by who said it. The long ones that were opened are known by what they
 * are: their place in the list changes as it is read again. */
function useDrawn(styles: Styles, connection: Connection) {
  const [opened, setOpened] = useState<ReadonlySet<string>>(new Set());
  const listen = useListening(connection);
  const drawn = (item: Said) => {
    if (item.role === "user") return <Wrote styles={styles} content={item.content} at={item.at} images={item.images} files={item.files} />;
    if (item.role === "notice") return <Notice text={item.content} time={saidAt(item.at, "from")} />;
    if (item.role !== "agent") return <Theirs text={item.content} time={saidAt(item.at, "theirs")} tools listen={listen} />;
    const key = `${item.at} ${item.from} ${item.content}`;
    return <From name={item.from} text={item.content} time={saidAt(item.at, "from")} open={opened.has(key)} onOpen={() => setOpened((was) => new Set(was).add(key))} />;
  };
  return (item: Said) =>
    item.interrupted ? (
      <View>
        {drawn(item)}
        <Text style={[styles.stopped, item.role === "user" && { alignSelf: "flex-end" }]}>Interrupted</Text>
      </View>
    ) : (
      drawn(item)
    );
}

function ChatView({
  styles,
  connection,
  opened,
  models,
  onAnswered,
  onBack,
  onForgotten,
}: {
  styles: Styles;
  connection: Connection;
  opened: Chat;
  models: Model[];
  onAnswered: () => void;
  onBack: () => void;
  onForgotten: () => void;
}) {
  const insets = useSafeAreaInsets();
  const [chat, setChat] = useState(opened);
  /** What was said, as its program has it; null while it is being read. */
  const [messages, setMessages] = useState<Said[] | null>(opened.sid ? null : []);
  const [menu, setMenu] = useState(false);
  const [typed, setTyped] = useDraft(opened.key);
  const [pendingFiles, setPendingFiles] = useState<string[]>([]);
  const [pending, setPending] = useState<string | null>(null);
  const [pendingAt, setPendingAt] = useState("");
  const [partial, setPartial] = useState("");
  const [stage, setStage] = useState("");
  const [problem, setProblem] = useState("");
  const abort = useRef<(() => void) | null>(null);
  const files = useAttachments(filesOf(connection), opened.key);

  useEffect(() => () => abort.current?.(), []);

  const { sid } = chat;
  const load = useCallback(async () => {
    if (!sid) return;
    setProblem("");
    try {
      setMessages((await machineHistory(connection, sid)).messages);
    } catch (error) {
      setMessages((now) => now || []);
      setProblem((error as { message?: string }).message || "Could not read the chat.");
    }
  }, [connection, sid]);
  useEffect(() => {
    if (opened.sid) load();
    // Only as it opens: what is said here is added as it comes.
    // eslint-disable-next-line react-hooks/exhaustive-deps
  }, []);

  const one = useOneAtATime();
  const sendTyped = (written = typed) => one.run(() => sendNow(written));

  async function sendNow(written: string) {
    const text = written.trim();
    if (!(text || files.ids.length) || pending !== null) return;
    const ids = files.ids;
    const names = files.names;
    const before = messages || [];
    const at = new Date().toISOString();
    const giveBack = files.take();
    setTyped("");
    setProblem("");
    setPending(text);
    setPendingFiles(names);
    setPendingAt(at);
    setPartial("");
    setStage("");
    const turn = send(
      connection,
      chat.key,
      { text, model: chat.model, ...(ids.length ? { files: ids } : {}) },
      { onStage: setStage, onPartial: (value) => setPartial(replyOf(value)) },
    );
    abort.current = turn.abort;
    const outcome = await turn.result;
    abort.current = null;
    setPending(null);
    setPartial("");
    if (outcome.ok) {
      setMessages([...before, { role: "user", content: text, at, files: names }, { role: "assistant", content: replyOf(outcome.output, outcome.text), at: new Date().toISOString() }]);
      setChat((now) => ({
        ...now,
        title: before.length ? now.title : titleOf(text || names.join(", ")),
        sid: outcome.sid || now.sid,
        ...(outcome.used ? { tokens: outcome.used.tokens, window: outcome.used.window } : {}),
      }));
      onAnswered();
    } else {
      setTyped((now) => givenBack(text, now));
      giveBack();
      setProblem(outcome.error.message);
    }
  }

  useSendWhenDue(files.due, sendTyped);

  const said = messages || [];
  const drawn = useDrawn(styles, connection);
  const shown: Said[] = pending === null ? said : [...said, { role: "user", content: pending, at: pendingAt, files: pendingFiles }];

  async function forget() {
    if (!(await confirmed("Delete this chat?", `"${chat.title}"`, "Delete"))) return;
    try {
      await forgetChat(connection, chat.key);
      onForgotten();
    } catch (error) {
      setProblem((error as { message?: string }).message || "It was not deleted.");
    }
  }

  return (
    <Conversation
      // It fills the screen under the status bar: nothing to measure, and the measure can be wrong.
      keyboardOffset={0}
      at={messages ? shown.length : -1}
      onRefresh={sid && pending === null ? load : undefined}
      follow={pending !== null}
      sent={pending === null ? undefined : shown.length}
      head={<>
        <Header styles={styles} title={chat.title} left={<BackButton styles={styles} label="Back to chats" onPress={onBack} />}
          right={<HeaderButton styles={styles} icon="more" label="Chat options" onPress={() => setMenu(true)} disabled={pending !== null} testID="header-more" />}
        />
        <Modal visible={menu} transparent animationType="none" onRequestClose={() => setMenu(false)}>
          <Pressable style={{ flex: 1 }} onPress={() => setMenu(false)} accessibilityLabel="Close menu">
            <View style={[styles.menu, { top: insets.top + HEADER_HEIGHT }]} accessibilityRole="menu">
              {/* Pulling up at the end does it too; a drag cannot be the only way. */}
              <Pressable style={styles.menuItem} accessibilityRole="menuitem" accessibilityLabel="Refresh chat" onPress={() => {
                setMenu(false);
                void load();
              }}>
                <Text style={styles.text}>Refresh</Text>
              </Pressable>
              <Pressable style={styles.menuItem} accessibilityRole="menuitem" accessibilityLabel="Delete chat" onPress={() => {
                setMenu(false);
                void forget();
              }}>
                <Text style={[styles.danger, { fontSize: 16 }]}>Delete</Text>
              </Pressable>
            </View>
          </Pressable>
        </Modal>
        <View style={{ paddingHorizontal: 16, paddingVertical: 8 }}>
          <Standing
            model={modelName(chat.model, models)}
            state={pending === null ? "idle" : "busy"}
            tokens={chat.tokens}
            window={chat.window ?? models.find((one) => one.id === chat.model)?.context_window}
          />
        </View>
      </>}
      items={shown}
      empty={messages ? <Text style={[styles.muted, { textAlign: "center", marginTop: 32 }]}>Write the first message.</Text> : <ActivityIndicator style={{ marginTop: 24 }} />}
      render={drawn}
      before={dayOver(shown)}
      tail={
          pending !== null ? (
            partial ? <Theirs text={partial} /> : <Working line={stage ? `${stage}…` : "Waiting…"} />
          ) : undefined
      }
    >
      {problem ? <Text style={[styles.error, { marginHorizontal: 16 }]}>{problem}</Text> : null}
      {files.problem ? <Text style={[styles.error, { marginHorizontal: 16 }]}>{files.problem}</Text> : null}
      <Composer
        value={typed}
        onChange={setTyped}
        onSend={(written) => {
          Keyboard.dismiss();
          sendTyped(written);
        }}
        onStop={pending !== null ? () => abort.current?.() : undefined}
        // It is chosen when the chat is begun, and stays.
        model={{ label: modelName(chat.model, models) }}
        label="Message"
        placeholder="Message"
        editable={pending === null && messages !== null}
        attached={files.attached}
        onRemove={files.remove}
        onRetry={files.retry}
        onRecord={files.record}
          recording={files.recording}
        actions={files.actions}
      />
    </Conversation>
  );
}

function makeStyles(c: Palette) {
  return StyleSheet.create({
    screen: { flex: 1, backgroundColor: c.background },
    header: { flexDirection: "row", alignItems: "center", height: HEADER_HEIGHT, paddingHorizontal: 4, borderBottomWidth: 1, borderColor: c.border, gap: 4 },
    headerSide: { flexDirection: "row", alignItems: "center" },
    headerButton: { width: HEADER_BUTTON, height: HEADER_BUTTON, alignItems: "center", justifyContent: "center" },
    limit: { height: HEADER_BUTTON, minWidth: HEADER_BUTTON, paddingHorizontal: 4, flexDirection: "row", alignItems: "center", justifyContent: "center", gap: 3 },
    limitText: { fontSize: 13, fontWeight: "600", fontVariant: ["tabular-nums"] },
    warn: { color: c.warnText },
    section: { color: c.text, fontSize: 15, fontWeight: "700" },
    headerTitle: { flex: 1, textAlign: "center", fontSize: 17, fontWeight: "700", color: c.text },
    headerTitleLeading: { textAlign: "left", paddingLeft: SPACE.m },
    link: { color: c.accent, fontSize: 16, fontWeight: "600" },
    form: { padding: 16, gap: 8 },
    label: { color: c.muted, fontSize: 13, fontWeight: "600", marginTop: 8 },
    // Its edge in `muted`: `border` was 1.31:1 (light) and 1.25:1 (dark), and a field's edge needs 3:1 (WCAG 1.4.11).
    field: { backgroundColor: c.card, color: c.text, borderColor: c.muted, borderWidth: 1, borderRadius: 10, paddingHorizontal: 12, paddingVertical: 10, fontSize: 16 },
    button: { backgroundColor: c.accent, borderRadius: 10, paddingHorizontal: 18, paddingVertical: 12, alignItems: "center", alignSelf: "flex-end" },
    buttonText: { color: c.onAccent, fontSize: 16, fontWeight: "700" },
    menu: { position: "absolute", right: 12, minWidth: 180, maxWidth: 260, backgroundColor: c.card, borderColor: c.border, borderWidth: 1, borderRadius: 12, paddingVertical: 6, elevation: 8, boxShadow: "0 4px 16px rgba(0,0,0,0.25)" },
    menuItem: { paddingHorizontal: 18, paddingVertical: 13 },
    blocking: { position: "absolute", top: HEADER_HEIGHT, left: 0, right: 0, bottom: 0, alignItems: "center", justifyContent: "center", backgroundColor: "rgba(0,0,0,0.35)" },
    blockingCard: { flexDirection: "row", alignItems: "center", gap: 12, maxWidth: "85%", backgroundColor: c.card, borderRadius: 12, padding: 18 },
    naming: { flexDirection: "row", alignItems: "center", gap: 8, paddingHorizontal: 16, paddingTop: 10 },
    // A line of state, not a message: no border, muted and small, so that it is not
    // taken for a bubble.
    notice: { color: c.muted, backgroundColor: c.card, borderRadius: 8, paddingHorizontal: 10, paddingVertical: 6, fontSize: 13 },
    tabs: { flexDirection: "row", marginHorizontal: 16, marginTop: 12, borderRadius: 10, borderWidth: 1, borderColor: c.border, overflow: "hidden" },
    tab: { flex: 1, paddingVertical: 8, alignItems: "center", backgroundColor: c.card },
    tabOn: { backgroundColor: c.accent },
    tabText: { color: c.text, fontSize: 14, fontWeight: "600" },
    tabTextOn: { color: c.onAccent },
    // Three lines, each shorter: the usual sign for a filter.
    filter: { width: 48, height: 48, borderRadius: 10, borderWidth: 1, borderColor: c.border, backgroundColor: c.card, alignItems: "center", justifyContent: "center", gap: 4 },
    filterOn: { borderColor: c.accent },
    filterLine: { height: 2, borderRadius: 1, backgroundColor: c.text },
    filterLineOn: { backgroundColor: c.accent },
    chip: { maxWidth: "100%", minHeight: TOUCH.compact, flexDirection: "row", alignItems: "center", gap: SPACE.s, paddingHorizontal: SPACE.m, borderRadius: 18, borderWidth: 1, borderColor: c.accent, backgroundColor: c.card },
    chipText: { color: c.text, fontSize: 14 },
    row: { flexDirection: "row", alignItems: "center", backgroundColor: c.card, borderRadius: 12, borderWidth: 1, borderColor: c.border, padding: 14, gap: 12 },
    draft: { color: c.accent, fontSize: 14 },
    // As high as the boxes, which are their text and padding: nothing here sets a height.
    stopped: { ...LINE.caption, color: c.muted, marginTop: SPACE.xxs, paddingHorizontal: SPACE.xs },
    countLine: { flexDirection: "row" },
    barBox: { minWidth: TOUCH.min + SPACE.m, paddingHorizontal: SPACE.xs, marginRight: SPACE.xs },
    limitsRow: { flexGrow: 1, justifyContent: "center", alignItems: "center", columnGap: SPACE.s },
    // Like StudyTutor's practice table: a rounded cell, the number above, its word under it in muted.
    // 1 + 2 + 17 + 13 + 2 + 1 = 36.
    countBox: { minWidth: 2 * TOUCH.compact, minHeight: TOUCH.compact, paddingHorizontal: SPACE.s, paddingVertical: SPACE.xxs, alignItems: "center", justifyContent: "center", borderRadius: RADIUS.s, borderWidth: 1, borderColor: c.border, backgroundColor: c.card },
    countFigure: { ...LINE.figure, ...TIGHT_TEXT, fontWeight: "700", fontVariant: ["tabular-nums"], color: c.text },
    countWord: { ...LINE.caption, ...TIGHT_TEXT, color: c.muted },
    claudeEdge: { color: c.claude },
    codexEdge: { color: c.codex },
    // A segmented control: one bordered strip, the chosen half filled with the accent.
    segments: { flexGrow: 1, flexDirection: "row", padding: SPACE.xxs, borderRadius: RADIUS.s, borderWidth: 1, borderColor: c.border, backgroundColor: c.card },
    // Alone on its line at large letters, it keeps a finger's height.
    segment: { flex: 1, minHeight: TOUCH.compact - 2 * (SPACE.xxs + 1), paddingHorizontal: SPACE.s, paddingVertical: SPACE.xs, borderRadius: RADIUS.s - SPACE.xxs, alignItems: "center", justifyContent: "center" },
    segmentOn: { backgroundColor: c.accent },
    segmentText: { ...LINE.label, ...TIGHT_TEXT, color: c.text, fontWeight: "500" },
    segmentTextOn: { color: c.onAccent, fontWeight: "700" },
    countWords: { flexGrow: 1, textAlign: "center", textAlignVertical: "center", minHeight: TOUCH.compact, lineHeight: TOUCH.compact },
    need: { color: c.text, fontSize: 14, fontWeight: "700" },
    marked: { flexDirection: "row", alignItems: "flex-start", gap: SPACE.xs },
    markedText: { flexShrink: 1, lineHeight: LINE.label.lineHeight + SPACE.xs },
    needs: { marginHorizontal: 16, marginBottom: 4, padding: 10, gap: 4, borderRadius: 10, borderWidth: 1, borderColor: c.accent, backgroundColor: c.card },
    within: { flexDirection: "row", alignItems: "center", justifyContent: "space-between", minHeight: 44, marginTop: 4 },
    withinText: { color: c.accent, fontSize: 14, flexShrink: 1 },
    setting: { flexDirection: "row", alignItems: "center", gap: 12, marginTop: 24 },
    rowTitle: { color: c.text, fontSize: 16, fontWeight: "600" },
    // In the middle of the title's first line, however many it has.
    rowLight: { justifyContent: "center" },
    muted: { color: c.muted, fontSize: 14 },
    error: { color: c.danger, fontSize: 14 },
    danger: { color: c.danger, fontSize: 14, fontWeight: "600" },
    text: { color: c.text, fontSize: 16 },
    sent: { color: c.onMine, fontSize: 14, marginTop: 2 },
    asked: { color: c.text, backgroundColor: c.sunken, borderRadius: 8, padding: 10, fontSize: 13, fontFamily: Platform.select({ ios: "Menlo", default: "monospace" }) },
    queued: { alignSelf: "flex-end", maxWidth: "85%", gap: 4, backgroundColor: c.card, borderColor: c.accent, borderWidth: 1, borderStyle: "dashed", borderRadius: 16, paddingHorizontal: 14, paddingVertical: 10 },
    queuedFailed: { borderColor: c.danger },
    // Three may not fit beside each other in the bubble of a phone: they go on to the next line, and
    // never out of it (2026-12-24: Send now stood half outside on a phone).
    queuedActions: { flexDirection: "row", flexWrap: "wrap", justifyContent: "flex-end", columnGap: 20, rowGap: 8, marginTop: 4 },
    paused: { flexDirection: "row", alignItems: "center", gap: 8 },
  });
}
