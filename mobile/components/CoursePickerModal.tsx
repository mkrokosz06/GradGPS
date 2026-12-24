import React, { useEffect, useState } from "react";
import {
  View, Text, TouchableOpacity, Modal, StyleSheet, ScrollView, ActivityIndicator, TextInput,
  FlatList, Dimensions,
} from "react-native";
import { TimelineCourse } from "../services/timelineService";
import { ChoicePayload } from "../services/userChoicesService";
import { searchSlotCourses, getGenEdDomains, getBreadthAreas, type SlotCourse, type GenEdDomain } from "../services/courseService";
import { useAuth } from "../context/AuthContext";

const WIN_H  = Dimensions.get("window").height;
const LIST_H = Math.round(WIN_H * 0.42);   // tall, scrollable results area

const SEASON: Record<string, string> = { FA: "Fall", SP: "Spring", SU: "Summer" };
/** "FA 2027" -> "Fall 2027". */
function termLabel_(t: string): string {
  const [s, y] = t.split(" ");
  return SEASON[s] ? `${SEASON[s]} ${y}` : t;
}

/**
 * Class selector — long-press (or tap the affordance on) a suggested course to
 * lock in which course fills the slot and/or which semester it lands in — its
 * own, or any term the server says it can move to without breaking a prerequisite.
 * Course swaps are offered only when the slot carries bounded `options`
 * (choose-one pairs, anchored pools); pinning works for any slot with a slot_key.
 */
export function CoursePickerModal({
  visible,
  course,
  term,
  termLabel,
  busy,
  onApply,
  onClear,
  onSubstitute,
  onClose,
}: {
  visible: boolean;
  course: TimelineCourse | null;
  term: string;
  termLabel: string;
  busy: boolean;
  onApply: (payload: ChoicePayload) => void;
  onClear: (slotKey: string) => void;
  onSubstitute?: (requirementCode: string, requirementTitle?: string) => void;
  onClose: () => void;
}) {
  const { userId } = useAuth();
  const options = course?.options ?? [];
  const searchable = !!course?.searchable;
  const isGenEd = course?.slot_kind === "gen_ed";
  const isBreadth = course?.pool_ref === "business_breadth";
  const useChips = isGenEd || isBreadth;   // pick a category/area chip, then a course
  const [selected, setSelected] = useState<string | null>(null);
  const [pinTerm, setPinTerm]   = useState<string | null>(null);   // null = GradGPS places it
  const [query, setQuery]       = useState("");
  const [results, setResults]   = useState<SlotCourse[]>([]);
  const [searching, setSearching] = useState(false);
  const [needsQuery, setNeedsQuery] = useState(false);
  const [domains, setDomains]   = useState<GenEdDomain[]>([]);
  const [chipsResolved, setChipsResolved] = useState(false);
  const [activeCat, setActiveCat] = useState<string | null>(null);
  const [disclaimer, setDisclaimer] = useState<string>("");

  // Re-sync local state each time a new slot is opened. For gen-ed slots, load
  // the student's remaining domains (chips) and preselect the suggested one.
  useEffect(() => {
    if (!visible || !course) return;
    setSelected(course.chosen_code ?? null);
    setPinTerm(course.pinned ? term : null);
    setQuery("");
    setResults([]);
    setNeedsQuery(false);
    setDomains([]);
    setChipsResolved(false);
    setDisclaimer("");

    const suggested = course.slot_key?.startsWith("gened:")
      ? course.slot_key.slice("gened:".length).split("#")[0].toUpperCase()
      : null;
    setActiveCat(suggested && suggested !== "GENERAL" ? suggested : null);

    if (isGenEd && userId) {
      getGenEdDomains(userId, course.slot_key ?? undefined)
        .then((ds) => {
          setDomains(ds);
          setActiveCat((cur) => {
            if (cur && ds.some((d) => d.code === cur)) return cur;
            // Keep the slot's own suggested domain when the student has no
            // remaining ones — a search over every gen-ed course still beats a
            // modal with nothing in it.
            return ds[0]?.code ?? cur;
          });
        })
        .catch(() => {})
        .finally(() => setChipsResolved(true));
    } else if (isBreadth && userId) {
      getBreadthAreas(userId)
        .then(({ areas, disclaimer: dc }) => {
          setDomains(areas.map((a) => ({ code: a.area, label: a.area })));
          setDisclaimer(dc || "");
          setActiveCat((cur) => cur ?? areas[0]?.area ?? null);   // first area
        })
        .catch(() => {})
        .finally(() => setChipsResolved(true));
    }
  }, [visible, course?.slot_key]);

  // Debounced course search for searchable slots (gen-ed by active domain; a
  // world-language pool searches its language courses directly).
  useEffect(() => {
    if (!visible || !searchable || !course?.slot_key || !userId) return;
    // Wait for the domain/area chips to resolve; once they have, search anyway
    // even if none came back (an all-domains-complete student still gets results
    // instead of an empty modal).
    if (useChips && !activeCat && !chipsResolved) return;
    let active = true;
    setSearching(true);
    const t = setTimeout(async () => {
      try {
        const res = await searchSlotCourses(
          userId, course.slot_key!, query.trim(), useChips ? activeCat ?? undefined : undefined,
        );
        if (!active) return;
        setResults(res.results);
        setNeedsQuery(res.needs_query);
      } catch {
        if (active) { setResults([]); setNeedsQuery(false); }
      } finally {
        if (active) setSearching(false);
      }
    }, 250);
    return () => { active = false; clearTimeout(t); };
  }, [visible, searchable, course?.slot_key, query, userId, activeCat, chipsResolved, isGenEd, isBreadth]);

  if (!course || !course.slot_key || !course.slot_kind) return null;

  const slotKey  = course.slot_key;
  const slotKind = course.slot_kind;
  const hasSwap  = options.length > 1;
  const canClear = !!course.chosen_code || !!course.pinned;

  const activeDomain = isGenEd ? domains.find((d) => d.code === activeCat) : undefined;
  const activeLabel = activeDomain?.label
    ?? (course.gen_ed_categories?.[0] ?? "").split(":")[0].trim();

  // Credits still needed for the active gen-ed domain — "1.5 cr still needed",
  // noting any credits already planned (selected) toward it.
  const fmtCr = (n: number) => (Number.isInteger(n) ? String(n) : n.toFixed(1));
  const creditsNote =
    activeDomain && activeDomain.remaining != null
      ? activeDomain.selected && activeDomain.selected > 0
        ? `${fmtCr(activeDomain.remaining)} cr still needed · ${fmtCr(activeDomain.selected)} selected`
        : `${fmtCr(activeDomain.remaining)} cr still needed`
      : "";

  const title = searchable
    ? isGenEd
      ? (activeLabel ? `Choose a ${activeLabel} course` : "Choose a gen-ed course")
      : isBreadth
      ? (activeLabel ? `${activeLabel} — pick a course` : "Choose a business breadth course")
      : course.course_code   // world-language pool: "World Language - Level Two…"
    : hasSwap ? "Choose your course" : course.course_code;
  const subtitle = searchable
    ? isBreadth
      ? "Pick an area, then a course from its two-piece sequence (6 cr from one area)."
      : "Search the courses that satisfy this requirement."
    : hasSwap ? "Pick which course fills this requirement."
    : course.course_title || "Lock this into a semester.";

  function save() {
    const payload: ChoicePayload = { slot_key: slotKey, slot_kind: slotKind };
    if (selected) payload.chosen_course = selected;
    if (pinTerm)  payload.pinned_term   = pinTerm;
    if (!payload.chosen_course && !payload.pinned_term) {
      onClear(slotKey);          // nothing selected — same as letting GradGPS decide
    } else {
      onApply(payload);
    }
  }

  return (
    <Modal visible={visible} transparent animationType="fade" statusBarTranslucent onRequestClose={onClose}>
      <View style={styles.backdrop}>
        <View style={[styles.card, searchable && { maxHeight: Math.round(WIN_H * 0.9), maxWidth: 460 }]}>
          <Text style={styles.title}>{title}</Text>
          <Text style={styles.subtitle}>{subtitle}</Text>

          {hasSwap && (
            <ScrollView style={styles.optionList} contentContainerStyle={{ paddingVertical: 4 }}>
              {options.map((o, i) => {
                const active = selected
                  ? selected.toUpperCase() === o.course_code.toUpperCase()
                  : false;
                return (
                  <TouchableOpacity
                    key={`${o.course_code}_${i}`}
                    style={[styles.option, active && styles.optionActive]}
                    activeOpacity={0.7}
                    onPress={() => setSelected(active ? null : o.course_code)}
                  >
                    <Text style={[styles.radio, active && styles.radioActive]}>
                      {active ? "◉" : "○"}
                    </Text>
                    <View style={{ flex: 1 }}>
                      <Text style={[styles.optionCode, active && styles.optionCodeActive]}>
                        {o.course_code}
                      </Text>
                      {o.course_title ? (
                        <Text style={styles.optionTitle} numberOfLines={1}>{o.course_title}</Text>
                      ) : null}
                    </View>
                    <Text style={styles.optionCr}>{o.credits} cr</Text>
                  </TouchableOpacity>
                );
              })}
            </ScrollView>
          )}

          {searchable && (
            // The list is what gives up height when the card hits its maximum. The
            // chip rows never do: a squeezed chip loses its label.
            <View style={{ marginBottom: 8, flexShrink: 1 }}>
              {useChips && domains.length > 0 && (
                <ScrollView
                  horizontal
                  style={styles.chipRow}
                  showsHorizontalScrollIndicator={false}
                  contentContainerStyle={{ paddingBottom: 8, gap: 6 }}
                >
                  {domains.map((d) => {
                    const on = d.code === activeCat;
                    return (
                      <TouchableOpacity
                        key={d.code}
                        onPress={() => setActiveCat(d.code)}
                        activeOpacity={0.7}
                        style={[styles.chip, on && styles.chipOn]}
                      >
                        <Text style={[styles.chipText, on && styles.chipTextOn]}>
                          {isBreadth ? d.label : d.code}
                        </Text>
                      </TouchableOpacity>
                    );
                  })}
                </ScrollView>
              )}
              {isGenEd && creditsNote ? (
                <Text style={styles.creditsNote}>{creditsNote}</Text>
              ) : null}
              {isBreadth && disclaimer ? (
                <Text style={styles.disclaimer}>{disclaimer}</Text>
              ) : null}

              <View style={styles.searchBar}>
                <Text style={styles.searchIcon}>⌕</Text>
                <TextInput
                  style={styles.searchInput}
                  placeholder="Search courses…"
                  placeholderTextColor="#94a3b8"
                  value={query}
                  onChangeText={setQuery}
                  autoCapitalize="characters"
                  autoCorrect={false}
                  returnKeyType="search"
                />
                {query.length > 0 && (
                  <TouchableOpacity onPress={() => setQuery("")} hitSlop={{ top: 8, bottom: 8, left: 8, right: 8 }}>
                    <Text style={styles.searchClear}>✕</Text>
                  </TouchableOpacity>
                )}
              </View>

              {searching ? (
                <ActivityIndicator color="#1a3a6b" style={{ marginTop: 24, height: LIST_H }} />
              ) : needsQuery && !query.trim() ? (
                <Text style={[styles.searchHint, { height: LIST_H }]}>Type a course code or name to search.</Text>
              ) : results.length === 0 ? (
                <Text style={[styles.searchHint, { height: LIST_H }]}>
                  {query.trim() ? "No matching courses." : "No courses found."}
                </Text>
              ) : (
                <FlatList
                  style={{ height: LIST_H, flexGrow: 0, flexShrink: 1 }}
                  data={results}
                  keyExtractor={(o, i) => `${o.course_code}_${i}`}
                  keyboardShouldPersistTaps="handled"
                  contentContainerStyle={{ paddingVertical: 4 }}
                  initialNumToRender={14}
                  windowSize={11}
                  renderItem={({ item: o }) => {
                    const active = selected ? selected.toUpperCase() === o.course_code.toUpperCase() : false;
                    return (
                      <TouchableOpacity
                        style={[styles.option, active && styles.optionActive]}
                        activeOpacity={0.7}
                        onPress={() => setSelected(active ? null : o.course_code)}
                      >
                        <Text style={[styles.radio, active && styles.radioActive]}>{active ? "◉" : "○"}</Text>
                        <View style={{ flex: 1 }}>
                          <Text style={[styles.optionCode, active && styles.optionCodeActive]}>{o.course_code}</Text>
                          {o.course_title ? (
                            <Text style={styles.optionTitle} numberOfLines={2}>{o.course_title}</Text>
                          ) : null}
                        </View>
                        <Text style={styles.optionCr}>{o.credits} cr</Text>
                      </TouchableOpacity>
                    );
                  }}
                />
              )}

              {selected && (
                <Text style={styles.selectedNote}>Selected: <Text style={styles.selectedCode}>{selected}</Text></Text>
              )}
            </View>
          )}

          {/* Semester — lock it where it is, or move it to any term it can
              legally sit in (the server's movable_terms). */}
          <Text style={styles.sectionLabel}>SEMESTER</Text>
          <ScrollView
            horizontal
            style={styles.chipRow}
            showsHorizontalScrollIndicator={false}
            contentContainerStyle={{ gap: 6, paddingBottom: 6 }}
          >
            {(course.movable_terms?.length ? course.movable_terms : [term]).map((t) => {
              const on = t === pinTerm;
              return (
                <TouchableOpacity
                  key={t}
                  onPress={() => setPinTerm(on ? null : t)}
                  activeOpacity={0.7}
                  style={[styles.chip, on && styles.chipOn]}
                >
                  <Text style={[styles.chipText, on && styles.chipTextOn]}>
                    {on ? "📌 " : ""}{termLabel_(t)}{t === term ? " · now" : ""}
                  </Text>
                </TouchableOpacity>
              );
            })}
          </ScrollView>
          <Text style={styles.pinCaption}>
            {!pinTerm
              ? "GradGPS places this. Tap a semester to lock it there."
              : pinTerm === term
              ? `Locked to ${termLabel}.`
              : `Moves to ${termLabel_(pinTerm)} and stays there.`}
          </Text>
          {course.pin_moved ? (
            <Text style={styles.note}>
              Your pinned term had already passed, so this moved to the earliest upcoming semester.
            </Text>
          ) : null}

          {/* "I already took something that counts for this" — the advisor
              workaround. It leaves this modal for the substitution picker, so it
              deliberately reads as a navigation row (icon chip + chevron) rather
              than a third toggle stacked with the options and the pin. Only
              offered for a slot naming a real course; a gen-ed or open-elective
              slot is a category, and the student picks a course for it above. */}
          {onSubstitute && !searchable && (!course.is_pool || !!selected) && (
            <>
              <View style={styles.divider} />
              <TouchableOpacity
                style={styles.subRow}
                activeOpacity={0.6}
                onPress={() => onSubstitute(selected ?? course!.course_code, course!.course_title)}
              >
                <View style={styles.subIcon}>
                  <Text style={styles.subIconGlyph}>⇄</Text>
                </View>
                <View style={{ flex: 1 }}>
                  <Text style={styles.subTitle}>Already took a class for this?</Text>
                  <Text style={styles.subCaption}>
                    Count a course your adviser approved instead.
                  </Text>
                </View>
                <Text style={styles.subChevron}>›</Text>
              </TouchableOpacity>
            </>
          )}

          {/* Actions */}
          <TouchableOpacity style={styles.primaryBtn} onPress={save} activeOpacity={0.85} disabled={busy}>
            {busy ? <ActivityIndicator color="#ffffff" /> : <Text style={styles.primaryBtnText}>Save</Text>}
          </TouchableOpacity>
          {canClear && (
            <TouchableOpacity
              style={styles.secondaryBtn}
              onPress={() => onClear(slotKey)}
              activeOpacity={0.7}
              disabled={busy}
            >
              <Text style={styles.secondaryBtnText}>Let GradGPS choose</Text>
            </TouchableOpacity>
          )}
          <TouchableOpacity style={styles.cancelBtn} onPress={onClose} activeOpacity={0.7} disabled={busy}>
            <Text style={styles.cancelBtnText}>Cancel</Text>
          </TouchableOpacity>
        </View>
      </View>
    </Modal>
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
  title:    { fontSize: 18, fontWeight: "800", color: "#0f172a", marginBottom: 4 },
  subtitle: { fontSize: 13, lineHeight: 19, color: "#64748b", marginBottom: 16 },

  optionList: { maxHeight: 260, marginBottom: 8 },
  option: {
    flexDirection: "row", alignItems: "center",
    paddingVertical: 11, paddingHorizontal: 12,
    borderRadius: 12, borderWidth: 1, borderColor: "#e2e8f0", marginBottom: 8,
  },
  optionActive: { borderColor: "#1a3a6b", backgroundColor: "#eff4fb" },
  radio:        { fontSize: 16, color: "#cbd5e1", marginRight: 10 },
  radioActive:  { color: "#1a3a6b" },
  optionCode:       { fontSize: 14, fontWeight: "700", color: "#334155" },
  optionCodeActive: { color: "#1a3a6b" },
  optionTitle:      { fontSize: 12, color: "#64748b", marginTop: 2, lineHeight: 16 },
  optionCr:         { fontSize: 11, color: "#94a3b8", marginLeft: 8 },

  searchBar: {
    flexDirection: "row", alignItems: "center",
    borderWidth: 1, borderColor: "#e2e8f0", borderRadius: 12,
    paddingHorizontal: 12, backgroundColor: "#f8fafc",
  },
  chipRow: { flexGrow: 0, flexShrink: 0 },
  chip: {
    paddingHorizontal: 12, paddingVertical: 6, borderRadius: 999,
    borderWidth: 1, borderColor: "#e2e8f0", backgroundColor: "#f8fafc",
  },
  chipOn:      { borderColor: "#1a3a6b", backgroundColor: "#1a3a6b" },
  chipText:    { fontSize: 12, fontWeight: "700", color: "#64748b" },
  chipTextOn:  { color: "#ffffff" },
  searchIcon:  { fontSize: 16, color: "#94a3b8", marginRight: 8 },
  searchInput: { flex: 1, paddingVertical: 11, fontSize: 14, color: "#111827" },
  searchClear: { fontSize: 13, color: "#94a3b8", paddingLeft: 8 },
  searchHint:  { fontSize: 13, color: "#94a3b8", textAlign: "center", marginTop: 16 },
  disclaimer:  { fontSize: 11, color: "#b45309", lineHeight: 15, marginBottom: 8 },
  creditsNote: { fontSize: 12, fontWeight: "700", color: "#1a3a6b", marginBottom: 8 },
  selectedNote: { fontSize: 12, color: "#64748b", marginTop: 2 },
  selectedCode: { color: "#1a3a6b", fontWeight: "700" },

  sectionLabel: {
    fontSize: 11, fontWeight: "700", color: "#94a3b8", letterSpacing: 0.8,
    marginTop: 8, marginBottom: 8,
  },
  pinCaption: { fontSize: 12, color: "#64748b", marginBottom: 4, lineHeight: 17 },

  note: { fontSize: 11, color: "#b45309", marginTop: 6, marginBottom: 2, lineHeight: 16 },

  divider: { height: 1, backgroundColor: "#f1f5f9", marginTop: 16, marginBottom: 2 },
  subRow: {
    flexDirection: "row", alignItems: "center",
    paddingVertical: 12, paddingHorizontal: 2,
  },
  subIcon: {
    width: 30, height: 30, borderRadius: 9,
    backgroundColor: "#e8eef7",
    alignItems: "center", justifyContent: "center",
    marginRight: 11,
  },
  subIconGlyph: { fontSize: 15, lineHeight: 19, color: "#1a3a6b", fontWeight: "700" },
  subTitle:     { fontSize: 13, fontWeight: "700", color: "#1e293b" },
  subCaption:   { fontSize: 11.5, color: "#94a3b8", marginTop: 2, lineHeight: 15 },
  subChevron:   { fontSize: 20, color: "#cbd5e1", fontWeight: "600", marginLeft: 8 },

  primaryBtn: {
    backgroundColor: "#1a3a6b", borderRadius: 14,
    paddingVertical: 15, alignItems: "center", marginTop: 12, marginBottom: 8,
  },
  primaryBtnText: { color: "#ffffff", fontSize: 15, fontWeight: "700" },
  secondaryBtn:     { paddingVertical: 10, alignItems: "center" },
  secondaryBtnText: { color: "#64748b", fontSize: 13, fontWeight: "600" },
  cancelBtn:     { paddingVertical: 6, alignItems: "center" },
  cancelBtnText: { color: "#94a3b8", fontSize: 13, fontWeight: "600" },
});
