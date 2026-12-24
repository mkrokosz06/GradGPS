import React, { useCallback, useEffect, useRef, useState } from "react";
import { ActivityIndicator, Modal, StyleSheet, Text, TouchableOpacity, View } from "react-native";
import AsyncStorage from "@react-native-async-storage/async-storage";
import { useFocusEffect } from "expo-router";
import type { Graduation, SlotRef, TimelineCourse, TimelineData } from "../services/timelineService";
import { deleteChoice, putChoice, type ChoicePayload } from "../services/userChoicesService";

/** The date the student already chose to keep, per user. The pop-up stays away
 *  until their graduation date changes; back on time clears it. */
const keptKey = (userId: string) => `gradgps_kept_grad_${userId}`;
const signature = (g: Graduation) => `${g.term}|${g.target}`;

const NUMBERS = ["zero", "one", "two", "three", "four", "five", "six"];
export function lateBy(g: Graduation): string {
  const n = g.terms_late ?? 1;
  return `${NUMBERS[n] ?? n} semester${n === 1 ? "" : "s"} after ${g.target_label}`;
}

function join(parts: string[]): string {
  return parts.length < 2 ? parts.join("")
    : `${parts.slice(0, -1).join(", ")} and ${parts[parts.length - 1]}`;
}

/** "ETI 302 and IST 256", "2 gen eds" */
function nameCourses(courses: SlotRef[]): string {
  const counts = new Map<string, number>();
  courses.forEach((c) => counts.set(c.name, (counts.get(c.name) ?? 0) + 1));
  return join([...counts].map(([name, n]) =>
    n === 1 ? name : name.startsWith("a ") ? `${n} ${name.slice(2)}s` : `${n} × ${name}`));
}

/** "ETI 302 in Summer 2027 and a gen ed in Summer 2028" */
function summerPlan(courses: SlotRef[]): string {
  const terms = [...new Set(courses.map((c) => c.term_label ?? ""))];
  return join(terms.map((t) => `${nameCourses(courses.filter((c) => c.term_label === t))} in ${t}`));
}

function reasonText(g: Graduation): string {
  const courses = g.reason?.courses ?? [];
  switch (g.reason?.kind) {
    case "chain":
      return `These have to be taken in order, one semester at a time:\n${
        (g.reason.chains ?? [courses]).slice(0, 3).map((c) => c.join(" → ")).join("\n")}`;
    case "pinned":
      return `You moved ${courses[0]} to ${g.reason.pinned_label}.`;
    case "credential":
      return `Adding ${courses[0]} is what takes your plan past ${g.target_label}.`;
    default:
      return `The classes you have left don't all fit by ${g.target_label}.`;
  }
}

type Move = { prev: { slot_key: string; slot_kind: any; chosen_course?: string; pinned_term?: string };
              name: string; moved: boolean; before: string | null; beforeLabel: string | null };

/** Put a slot back to an earlier decision (or to "GradGPS decides"). */
async function restore(userId: string, prev: Move["prev"]) {
  if (prev.chosen_course || prev.pinned_term) await putChoice(userId, prev);
  else await deleteChoice(userId, prev.slot_key);
}

/**
 * The "you're on track to finish late" pop-up, shared by Home and Timeline.
 * Checks every timeline it is given, so it appears as soon as a rebuilt plan
 * (transcript upload, class change) runs past senior spring.
 *
 * `blocked`: another modal is open. iOS can't present two, so this one waits.
 */
export function useGraduationPrompt({ userId, timeline, blocked, onChanged }: {
  userId: string | null;
  timeline: TimelineData | null;
  blocked: boolean;
  onChanged: () => Promise<void>;
}) {
  const [visible, setVisible] = useState(false);
  const [busy, setBusy]       = useState(false);
  const [error, setError]     = useState(false);
  const [focused, setFocused] = useState(false);
  const [undo, setUndo]       = useState<Move | null>(null);
  const move = useRef<Move | null>(null);

  // Both tabs stay mounted; only the one on screen may open the pop-up.
  useFocusEffect(useCallback(() => {
    setFocused(true);
    return () => { setFocused(false); setVisible(false); };
  }, []));

  const grad = timeline?.graduation ?? null;
  const late = !!grad && grad.on_time === false;
  const stale = !!timeline?.transcript_stale;   // asked for a new transcript first

  useEffect(() => {
    if (!userId || !timeline || !focused || blocked) return;
    if (!late || !grad) {
      setVisible(false);
      setUndo(null);
      move.current = null;
      if (grad?.on_time) AsyncStorage.removeItem(keptKey(userId)).catch(() => {});
      return;
    }
    // Did the move they just saved cause this?
    const m = move.current;
    move.current = null;
    setUndo(m && m.before !== grad.term ? m : null);
    if (stale) return;
    let active = true;
    // Lets a modal that just closed finish dismissing.
    const t = setTimeout(async () => {
      const kept = await AsyncStorage.getItem(keptKey(userId)).catch(() => null);
      if (active && kept !== signature(grad)) { setError(false); setVisible(true); }
    }, 450);
    return () => { active = false; clearTimeout(t); };
  }, [userId, timeline, focused, blocked]);

  /** Call before saving a class-selector change, so it can be undone. */
  const noteMove = useCallback((course: TimelineCourse, term: string, next: ChoicePayload) => {
    if (!course.slot_key || !course.slot_kind) return;
    move.current = {
      name: course.chosen_code ?? course.course_code,
      moved: !!next.pinned_term && next.pinned_term !== term,
      before: grad?.term ?? null,
      beforeLabel: grad?.label ?? null,
      prev: {
        slot_key: course.slot_key, slot_kind: course.slot_kind,
        chosen_course: course.chosen_code ?? undefined,
        pinned_term: course.pinned ? term : undefined,
      },
    };
  }, [grad?.term, grad?.label]);

  async function run(change: () => Promise<void>) {
    setBusy(true);
    setError(false);
    try {
      await change();
      setVisible(false);
      await onChanged();
    } catch {
      setError(true);
    } finally {
      setBusy(false);
    }
  }

  const addSummer = () => run(async () => {
    for (const c of grad!.summer!.courses) {
      await putChoice(userId!, {
        slot_key: c.slot_key, slot_kind: c.slot_kind, pinned_term: c.term,
        chosen_course: c.chosen_course ?? undefined,
      });
    }
  });
  const undoMove = () => run(() => restore(userId!, undo!.prev));
  const unpin = () => run(() => restore(userId!, {
    slot_key: grad!.unpin!.slot_key, slot_kind: grad!.unpin!.slot_kind,
    chosen_course: grad!.unpin!.chosen_course ?? undefined,
  }));
  const keep = () => {
    if (userId && grad) AsyncStorage.setItem(keptKey(userId), signature(grad)).catch(() => {});
    setVisible(false);
  };

  const summer = grad?.summer;
  const modal = late && grad ? (
    <Modal visible={visible} transparent animationType="fade" onRequestClose={keep}>
      <View style={styles.backdrop}>
        <View style={styles.card}>
          <Text style={styles.title}>You're on track to finish {grad.label}</Text>
          <Text style={styles.sub}>That's {lateBy(grad)}.</Text>
          <Text style={styles.body}>
            {undo ? `${undo.moved ? "Moving" : "Changing"} ${undo.name} pushed it back${
              undo.beforeLabel ? ` from ${undo.beforeLabel}` : ""}.` : reasonText(grad)}
          </Text>
          {summer ? (
            <View style={styles.box}>
              <Text style={styles.boxText}>
                Taking <Text style={styles.strong}>{summerPlan(summer.courses)}</Text> would get you
                back to <Text style={styles.strong}>{summer.graduates_label}</Text>.
              </Text>
              <Text style={styles.small}>
                {summer.with_internship ? "Your internship is planned for a summer too. " : ""}
                Not every class runs in the summer, so check LionPATH first.
              </Text>
            </View>
          ) : !undo && !grad.unpin ? (
            <Text style={styles.body}>
              Summer classes alone wouldn't fix it. Your adviser can go over other options.
            </Text>
          ) : null}
          {grad.estimated ? (
            <Text style={styles.small}>We estimated your class year from your transfer credits.</Text>
          ) : null}
          {error ? <Text style={styles.error}>Couldn't save that. Please try again.</Text> : null}

          {busy ? <ActivityIndicator color="#1a3a6b" style={{ marginVertical: 24 }} /> : (
            <View style={{ marginTop: 16 }}>
              {summer ? (
                <TouchableOpacity style={styles.primary} onPress={addSummer} activeOpacity={0.85}>
                  <Text style={styles.primaryText}>
                    Add summer class{summer.courses.length > 1 ? "es" : ""}
                  </Text>
                </TouchableOpacity>
              ) : null}
              {undo ? (
                <TouchableOpacity style={summer ? styles.secondary : styles.primary} onPress={undoMove} activeOpacity={0.8}>
                  <Text style={summer ? styles.secondaryText : styles.primaryText}>
                    {undo.moved ? "Undo move" : "Undo change"}
                  </Text>
                </TouchableOpacity>
              ) : grad.unpin ? (
                <TouchableOpacity style={styles.primary} onPress={unpin} activeOpacity={0.85}>
                  <Text style={styles.primaryText}>Let GradGPS place {grad.unpin.name}</Text>
                </TouchableOpacity>
              ) : null}
              <TouchableOpacity style={styles.secondary} onPress={keep} activeOpacity={0.7}>
                <Text style={styles.secondaryText}>Keep my plan</Text>
              </TouchableOpacity>
            </View>
          )}
        </View>
      </View>
    </Modal>
  ) : null;

  return { modal, noteMove, reopen: () => { setError(false); setVisible(true); } };
}

/** Small amber line under a semester that is below full-time. */
export function FullTimeNotice({ credits, needed, minimum }: { credits: number; needed: number; minimum: number }) {
  return (
    <View style={styles.notice}>
      <Text style={styles.noticeText}>
        This semester is {credits} credits. Full-time is {minimum}, so you'd need {needed} more to stay full-time.
      </Text>
    </View>
  );
}

const styles = StyleSheet.create({
  backdrop: {
    flex: 1, backgroundColor: "rgba(15,23,42,0.55)",
    alignItems: "center", justifyContent: "center", paddingHorizontal: 28,
  },
  card: {
    backgroundColor: "#ffffff", borderRadius: 20,
    paddingVertical: 24, paddingHorizontal: 22, width: "100%", maxWidth: 400,
  },
  title:  { fontSize: 18, fontWeight: "800", color: "#0f172a" },
  sub:    { fontSize: 14, fontWeight: "600", color: "#b45309", marginTop: 4 },
  body:   { fontSize: 14, lineHeight: 20, color: "#475569", marginTop: 12 },
  strong: { fontWeight: "700", color: "#1a3a6b" },
  box:     { backgroundColor: "#eff4fb", borderRadius: 12, padding: 14, marginTop: 14 },
  boxText: { fontSize: 14, lineHeight: 20, color: "#334155" },
  small:   { fontSize: 12, lineHeight: 17, color: "#64748b", marginTop: 8 },
  error:   { fontSize: 13, color: "#b91c1c", marginTop: 12 },
  primary: {
    backgroundColor: "#1a3a6b", borderRadius: 12, paddingVertical: 14, alignItems: "center",
  },
  primaryText:   { color: "#ffffff", fontSize: 15, fontWeight: "700" },
  secondary:     { paddingVertical: 12, alignItems: "center", marginTop: 4 },
  secondaryText: { color: "#475569", fontSize: 14, fontWeight: "600" },
  notice: {
    backgroundColor: "#fffbeb", borderColor: "#fde68a", borderWidth: 1,
    borderRadius: 12, paddingHorizontal: 12, paddingVertical: 10, marginBottom: 12,
  },
  noticeText: { fontSize: 12, lineHeight: 17, color: "#92400e" },
});
