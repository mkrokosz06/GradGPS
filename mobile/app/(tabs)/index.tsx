import React, { useCallback, useState } from "react";
import {
  View,
  Text,
  ScrollView,
  TouchableOpacity,
  ActivityIndicator,
  RefreshControl,
} from "react-native";
import { SafeAreaView } from "react-native-safe-area-context";
import { useFocusEffect, useRouter } from "expo-router";
import { NavHeader } from "../../components/NavHeader";
import { CoursePickerModal } from "../../components/CoursePickerModal";
import { SubstitutionModal } from "../../components/SubstitutionModal";
import { useAuth } from "../../context/AuthContext";
import { getAudit, type AuditSummary } from "../../services/auditService";
import { getTimeline, type TimelineData, type TimelineCourse, type Semester, type TranscriptStale } from "../../services/timelineService";
import { putChoice, deleteChoice, type ChoicePayload } from "../../services/userChoicesService";
import { useInProgressEditor } from "../../components/InProgressEditor";
import { FullTimeNotice, useGraduationPrompt } from "../../components/GraduationPrompt";
import { openFocusPicker } from "../../components/ApplicationFocusCard";

// ── Helpers ───────────────────────────────────────────────────────────────────

function greeting(name: string | null): string {
  const hour = new Date().getHours();
  const sal  = hour < 12 ? "Good morning" : hour < 17 ? "Good afternoon" : "Good evening";
  const first = name?.trim().split(" ")[0] ?? null;
  return first ? `${sal}, ${first}` : sal;
}

function courseType(c: TimelineCourse): { label: string; bg: string; color: string } {
  if (c.is_pool || (c.gen_ed_categories && c.gen_ed_categories.length > 0)) {
    return { label: "Gen Ed / Elective", bg: "#f0fdf4", color: "#15803d" };
  }
  return { label: "Required", bg: "#f0f4ff", color: "#1a3a6b" };
}

// ── State 1: Welcome ──────────────────────────────────────────────────────────

function WelcomeState() {
  const router = useRouter();
  return (
    <ScrollView
      contentContainerStyle={{
        flexGrow: 1, paddingHorizontal: 16, paddingTop: 8,
        paddingBottom: 48, justifyContent: "center",
      }}
      showsVerticalScrollIndicator={false}
    >
      <View style={{
        backgroundColor: "#ffffff", borderRadius: 20,
        paddingHorizontal: 24, paddingVertical: 32,
        borderWidth: 1, borderColor: "#eef2f7",
      }}>
        <View style={{
          alignSelf: "flex-start", flexDirection: "row", alignItems: "center", gap: 8,
          backgroundColor: "#fffbeb", borderRadius: 999,
          paddingHorizontal: 12, paddingVertical: 6, marginBottom: 20,
          borderWidth: 1, borderColor: "#fde68a",
        }}>
          <View style={{ width: 6, height: 6, borderRadius: 3, backgroundColor: "#E8C84B" }} />
          <Text style={{ color: "#92400e", fontSize: 11, fontWeight: "800", letterSpacing: 1.5 }}>
            GET STARTED
          </Text>
        </View>
        <Text style={{
          color: "#1a3a6b", fontSize: 30, fontWeight: "900",
          lineHeight: 36, marginBottom: 12, letterSpacing: -0.5,
        }}>
          Your Penn State degree, mapped.
        </Text>
        <Text style={{
          color: "#64748b", fontSize: 15, lineHeight: 23, marginBottom: 28,
        }}>
          Build your 4-year plan, track your progress, and know exactly what's left — all in one place.
        </Text>
        <TouchableOpacity
          activeOpacity={0.85}
          onPress={() => router.navigate("/major" as any)}
          style={{
            backgroundColor: "#1a3a6b", borderRadius: 14,
            paddingVertical: 16, alignItems: "center",
          }}
        >
          <Text style={{ color: "#ffffff", fontSize: 16, fontWeight: "800" }}>Choose your major →</Text>
        </TouchableOpacity>
        <Text style={{ color: "#94a3b8", fontSize: 12, textAlign: "center", marginTop: 14 }}>
          Takes about a minute.
        </Text>
      </View>
    </ScrollView>
  );
}

// ── No-transcript banner (shown instead of CurrentSemesterStrip) ──────────────

function NoTranscriptBanner() {
  const router = useRouter();
  return (
    <TouchableOpacity
      activeOpacity={0.85}
      onPress={() => router.navigate("/upload" as any)}
      style={{
        backgroundColor: "#fffbeb", borderRadius: 16,
        paddingHorizontal: 18, paddingVertical: 14,
        marginBottom: 14, borderWidth: 1, borderColor: "#fde68a",
        flexDirection: "row", alignItems: "center", gap: 12,
      }}
    >
      <View style={{ flex: 1 }}>
        <Text style={{ color: "#92400e", fontSize: 13, fontWeight: "700", marginBottom: 2 }}>
          Projected plan — no transcript
        </Text>
        <Text style={{ color: "#a16207", fontSize: 12, lineHeight: 17 }}>
          Upload your transcript or enter your classes to track completed courses and personalize this timeline.
        </Text>
      </View>
      <Text style={{ color: "#92400e", fontSize: 16 }}>→</Text>
    </TouchableOpacity>
  );
}

// ── Out-of-date transcript banner ─────────────────────────────────────────────

/** "FA 2026" -> "Fall 2026". */
function termName(t: string): string {
  const [season, year] = t.split(" ");
  const word = season === "FA" ? "Fall" : season === "SP" ? "Spring" : season === "SU" ? "Summer" : season;
  return `${word} ${year ?? ""}`.trim();
}

/** The transcript is from an earlier term, so the plan is guessing at this
 *  semester. Self-reported students update their classes; everyone else
 *  uploads the newer transcript. */
function StaleTranscriptBanner({ stale, selfReported }: { stale: TranscriptStale; selfReported: boolean }) {
  const router = useRouter();
  const from = termName(stale.transcript_term);
  const now  = termName(stale.current_term);
  return (
    <TouchableOpacity
      activeOpacity={0.85}
      onPress={() => selfReported
        ? router.navigate("/enter-classes" as any)
        : router.navigate({ pathname: "/upload", params: { stale: from } } as any)}
      style={{
        backgroundColor: "#fffbeb", borderRadius: 16,
        paddingHorizontal: 18, paddingVertical: 14,
        marginBottom: 14, borderWidth: 1, borderColor: "#fde68a",
        flexDirection: "row", alignItems: "center", gap: 12,
      }}
    >
      <View style={{ flex: 1 }}>
        <Text style={{ color: "#92400e", fontSize: 13, fontWeight: "700", marginBottom: 2 }}>
          {selfReported ? `Your classes are from ${from}` : `Your transcript is from ${from}`}
        </Text>
        <Text style={{ color: "#a16207", fontSize: 12, lineHeight: 17 }}>
          {selfReported
            ? `Add your ${now} classes so your plan stays accurate.`
            : `Upload your latest transcript to add your ${from} grades and ${now} classes.`}
        </Text>
      </View>
      <Text style={{ color: "#92400e", fontSize: 16 }}>→</Text>
    </TouchableOpacity>
  );
}

// ── State 3: Registration view ────────────────────────────────────────────────

function CurrentSemesterStrip({ semester, credits, onEditInProgress }: { semester: Semester; credits: number; onEditInProgress?: (course: TimelineCourse) => void }) {
  const router   = useRouter();
  const courses  = semester.courses.filter((c) => !c.is_pool);
  const shown    = courses.slice(0, 3);
  const extra    = courses.length - shown.length;

  return (
    <TouchableOpacity
      activeOpacity={0.85}
      onPress={() => router.navigate("/timeline" as any)}
      style={{
        backgroundColor: "#ffffff", borderRadius: 16,
        paddingHorizontal: 18, paddingVertical: 14,
        marginBottom: 14, borderWidth: 1, borderColor: "#f1f5f9",
        shadowColor: "#1a3a6b", shadowOffset: { width: 0, height: 2 },
        shadowOpacity: 0.06, shadowRadius: 6, elevation: 2,
      }}
    >
      <View style={{ flexDirection: "row", alignItems: "center", justifyContent: "space-between" }}>
        <View style={{ flex: 1 }}>
          <View style={{ flexDirection: "row", alignItems: "center", marginBottom: 8, gap: 8 }}>
            <Text style={{ color: "#1a3a6b", fontSize: 15, fontWeight: "800" }}>
              {semester.label}
            </Text>
            <View style={{
              backgroundColor: "#fef3c7", borderRadius: 6,
              paddingHorizontal: 8, paddingVertical: 2,
            }}>
              <Text style={{ color: "#92400e", fontSize: 10, fontWeight: "700" }}>
                {semester.projected ? "Planned" : "In Progress"}
              </Text>
            </View>
          </View>
          {onEditInProgress ? (
            <View style={{ flexDirection: "row", flexWrap: "wrap", alignItems: "center" }}>
              {shown.map((c, i) => (
                <View key={`${c.course_code}_${i}`} style={{ flexDirection: "row", alignItems: "center" }}>
                  {i > 0 ? <Text style={{ color: "#cbd5e1", fontSize: 12 }}> · </Text> : null}
                  <TouchableOpacity
                    onPress={() => onEditInProgress(c)}
                    hitSlop={{ top: 6, bottom: 6, left: 4, right: 4 }}
                  >
                    <Text style={{ color: "#2a5298", fontSize: 12, fontWeight: "600" }}>{c.course_code}</Text>
                  </TouchableOpacity>
                </View>
              ))}
              {extra > 0 ? <Text style={{ color: "#94a3b8", fontSize: 12 }}>{` · +${extra} more`}</Text> : null}
            </View>
          ) : (
            <Text style={{ color: "#94a3b8", fontSize: 12 }}>
              {shown.map((c) => c.course_code).join(" · ")}
              {extra > 0 ? ` · +${extra} more` : ""}
            </Text>
          )}
        </View>
        <View style={{ alignItems: "flex-end", marginLeft: 12 }}>
          <Text style={{ color: "#1a3a6b", fontSize: 18, fontWeight: "800" }}>{credits}</Text>
          <Text style={{ color: "#94a3b8", fontSize: 10 }}>credits</Text>
        </View>
      </View>
    </TouchableOpacity>
  );
}

function RegistrationCourseRow({ course, onEdit, onEditInProgress }: { course: TimelineCourse; onEdit?: (course: TimelineCourse) => void; onEditInProgress?: (course: TimelineCourse) => void }) {
  const router = useRouter();
  const type   = courseType(course);

  if (course.is_pool) {
    // Single gen ed category slot (one per missing category)
    const cats = course.gen_ed_categories;
    const isGenEdSlot = cats && cats.length === 1
      && course.pool_needed_credits == null
      && course.pool_needed_courses == null;

    let poolLabel: string;
    if (isGenEdSlot) {
      poolLabel = `Gen Ed — ${cats![0]}`;
    } else if (course.pool_ref === "application_focus") {
      // The server names it: "Application Focus (please select one)" before a
      // focus is picked, "<area> course" after — not a generic elective pool.
      poolLabel = course.course_code;
    } else if (course.pool_needed_credits == null && course.pool_needed_courses == null) {
      // A plan placeholder with no stated size ("General Education", "Pick from
      // … List"): the server's own label, as the timeline shows it.
      poolLabel = course.course_code;
    } else {
      const needed = course.pool_needed_credits ?? course.pool_needed_courses ?? 0;
      const unit   = course.pool_needed_credits != null ? "credits" : "courses";
      poolLabel = `Elective Pool — ${needed} ${unit}`;
    }

    // Searchable gen-ed slots are actionable — tap/long-press to search for a course.
    const poolActionable = !!onEdit && !!course.slot_key && course.status === "missing"
      && (!!course.searchable || (course.options?.length ?? 0) > 1 || !!course.needs_focus);
    return (
      <TouchableOpacity
        activeOpacity={poolActionable ? 0.75 : 1}
        onPress={poolActionable ? () => onEdit!(course) : undefined}
        onLongPress={poolActionable ? () => onEdit!(course) : undefined}
        delayLongPress={250}
        style={{
          flexDirection: "row", alignItems: "center",
          paddingVertical: 14, paddingHorizontal: 18,
          borderBottomWidth: 1, borderBottomColor: "#f8fafc",
          opacity: poolActionable ? 1 : 0.55,
        }}
      >
        <View style={{
          width: 9, height: 9, borderRadius: 4.5,
          borderWidth: 2, borderColor: "#cbd5e1", marginRight: 14,
        }} />
        <View style={{ flex: 1 }}>
          <Text style={{ color: "#64748b", fontSize: 13, fontWeight: "600" }}>
            {poolLabel}
          </Text>
        </View>
        {poolActionable ? (
          <View style={{
            flexDirection: "row", alignItems: "center",
            backgroundColor: "#eff4fb", borderRadius: 999,
            paddingHorizontal: 8, paddingVertical: 2,
            borderWidth: 1, borderColor: "#dbe6f5",
          }}>
            <Text style={{ color: "#2a5298", fontSize: 11, fontWeight: "700" }}>Choose ›</Text>
          </View>
        ) : (
          <View style={{
            backgroundColor: type.bg, borderRadius: 7,
            paddingHorizontal: 9, paddingVertical: 4,
          }}>
            <Text style={{ color: type.color, fontSize: 10, fontWeight: "700" }}>{type.label}</Text>
          </View>
        )}
      </TouchableOpacity>
    );
  }

  const pairCodes = course.course_code.includes(" or ")
    ? course.course_code.split(" or ").map((s) => s.trim())
    : null;

  const actionable = !!onEdit && !!course.slot_key && course.status === "missing";
  const hasSwap    = (course.options?.length ?? 0) > 1;
  const inProgressEditable = !!onEditInProgress && course.status === "in_progress";

  const handlePress = () => {
    if (pairCodes) {
      router.push(`/course/${encodeURIComponent(pairCodes[0])}?pair=${encodeURIComponent(pairCodes[1])}` as any);
    } else {
      router.push(`/course/${encodeURIComponent(course.course_code)}` as any);
    }
  };

  return (
    <TouchableOpacity
      activeOpacity={0.75}
      onPress={handlePress}
      onLongPress={
        actionable ? () => onEdit!(course)
        : inProgressEditable ? () => onEditInProgress!(course)
        : undefined
      }
      delayLongPress={250}
      style={{
        flexDirection: "row", alignItems: "center",
        paddingVertical: 14, paddingHorizontal: 18,
        borderBottomWidth: 1, borderBottomColor: "#f8fafc",
      }}
    >
      {/* Unchecked circle — visual checklist feel */}
      <View style={{
        width: 20, height: 20, borderRadius: 10,
        borderWidth: 2, borderColor: "#d1d9e6",
        marginRight: 14, flexShrink: 0,
      }} />

      <View style={{ flex: 1 }}>
        <View style={{ flexDirection: "row", alignItems: "center" }}>
          {course.pinned ? <Text style={{ fontSize: 11, marginRight: 4 }}>📌</Text> : null}
          <Text style={{ color: "#1a3a6b", fontSize: 14, fontWeight: "700" }}>
            {course.course_code}
          </Text>
          {course.course_title ? (
            <Text style={{ color: "#1a3a6b", fontSize: 13, fontWeight: "500", marginLeft: 6, flex: 1 }} numberOfLines={1}>
              {`- ${course.course_title}`}
            </Text>
          ) : null}
        </View>
      </View>

      <View style={{ alignItems: "flex-end", gap: 6, marginLeft: 10 }}>
        <View style={{
          backgroundColor: type.bg, borderRadius: 7,
          paddingHorizontal: 9, paddingVertical: 4,
        }}>
          <Text style={{ color: type.color, fontSize: 10, fontWeight: "700" }}>{type.label}</Text>
        </View>
        {actionable ? (
          <TouchableOpacity
            onPress={() => onEdit!(course)}
            hitSlop={{ top: 8, bottom: 8, left: 8, right: 8 }}
            style={{
              flexDirection: "row", alignItems: "center",
              backgroundColor: "#eff4fb", borderRadius: 999,
              paddingHorizontal: 8, paddingVertical: 2,
              borderWidth: 1, borderColor: "#dbe6f5",
            }}
          >
            <Text style={{ color: "#2a5298", fontSize: 11, fontWeight: "700" }}>
              {hasSwap ? `${course.options!.length} options ›` : "Edit ›"}
            </Text>
          </TouchableOpacity>
        ) : inProgressEditable ? (
          <TouchableOpacity
            onPress={() => onEditInProgress!(course)}
            hitSlop={{ top: 8, bottom: 8, left: 8, right: 8 }}
            style={{
              flexDirection: "row", alignItems: "center",
              backgroundColor: "#fef6e7", borderRadius: 999,
              paddingHorizontal: 8, paddingVertical: 2,
              borderWidth: 1, borderColor: "#f5e2c0",
            }}
          >
            <Text style={{ color: "#b45309", fontSize: 11, fontWeight: "700" }}>Edit ›</Text>
          </TouchableOpacity>
        ) : (
          <Text style={{ color: "#6b7280", fontSize: 11 }}>Tap for course details</Text>
        )}
      </View>
    </TouchableOpacity>
  );
}

function RegistrationSection({
  semester,
  audit,
  onEditCourse,
  onEditInProgress,
}: {
  semester: Semester;
  audit: AuditSummary;
  onEditCourse?: (course: TimelineCourse, term: string, termLabel: string) => void;
  onEditInProgress?: (course: TimelineCourse) => void;
}) {
  const router  = useRouter();
  const courses = semester.courses;

  return (
    <View style={{
      backgroundColor: "#ffffff", borderRadius: 20,
      borderWidth: 1, borderColor: "#f1f5f9",
      shadowColor: "#1a3a6b", shadowOffset: { width: 0, height: 3 },
      shadowOpacity: 0.07, shadowRadius: 10, elevation: 3,
      overflow: "hidden",
    }}>
      {/* Section header */}
      <View style={{ paddingHorizontal: 18, paddingTop: 20, paddingBottom: 16 }}>
        <Text style={{
          color: "#94a3b8", fontSize: 11, fontWeight: "700",
          letterSpacing: 0.9, marginBottom: 6,
        }}>
          PLAN YOUR REGISTRATION
        </Text>
        <Text style={{ color: "#1a3a6b", fontSize: 21, fontWeight: "900" }}>
          {semester.label}
        </Text>
        <Text style={{ color: "#64748b", fontSize: 13, marginTop: 4 }}>
          {courses.filter((c) => !c.is_pool).length} courses recommended · ~{semester.credits} credits
        </Text>
      </View>

      {semester.below_full_time ? (
        <View style={{ paddingHorizontal: 18 }}>
          <FullTimeNotice credits={semester.credits} {...semester.below_full_time} />
        </View>
      ) : null}

      {/* Divider */}
      <View style={{ height: 1, backgroundColor: "#f1f5f9", marginBottom: 4 }} />

      {/* Course list */}
      {courses.map((c, i) => (
        <RegistrationCourseRow
          key={`${c.course_code}_${i}`}
          course={c}
          onEdit={onEditCourse ? (course) => onEditCourse(course, semester.term, semester.label) : undefined}
          onEditInProgress={onEditInProgress}
        />
      ))}

      {/* Footer */}
      <TouchableOpacity
        activeOpacity={0.75}
        onPress={() => router.navigate("/timeline" as any)}
        style={{
          flexDirection: "row", justifyContent: "center", alignItems: "center",
          paddingVertical: 16, borderTopWidth: 1, borderTopColor: "#f8fafc",
          gap: 6,
        }}
      >
        <Text style={{ color: "#2a5298", fontSize: 13, fontWeight: "700" }}>
          View full degree plan
        </Text>
        <Text style={{ color: "#2a5298", fontSize: 13 }}>→</Text>
      </TouchableOpacity>
    </View>
  );
}

function AllDoneCard({ gradLabel }: { gradLabel: string | null }) {
  return (
    <View style={{
      backgroundColor: "#1a3a6b", borderRadius: 20, padding: 28,
      alignItems: "center",
    }}>
      <Text style={{ color: "#E8C84B", fontSize: 32, marginBottom: 12 }}>🎓</Text>
      <Text style={{ color: "#ffffff", fontSize: 20, fontWeight: "800", marginBottom: 8, textAlign: "center" }}>
        You're all set
      </Text>
      <Text style={{ color: "rgba(255,255,255,0.6)", fontSize: 14, textAlign: "center", lineHeight: 20 }}>
        No more semesters to plan.
        {gradLabel ? ` Estimated graduation: ${gradLabel}.` : ""}
      </Text>
    </View>
  );
}

// ── Main screen ───────────────────────────────────────────────────────────────

export default function HomeScreen() {
  const { userId, name } = useAuth();
  const router = useRouter();

  const [audit,      setAudit]      = useState<AuditSummary | null>(null);
  const [timeline,   setTimeline]   = useState<TimelineData | null>(null);
  const [loading,    setLoading]    = useState(true);
  const [refreshing, setRefreshing] = useState(false);
  const [editing, setEditing] = useState<{ course: TimelineCourse; term: string; label: string } | null>(null);
  const [substituting, setSubstituting] = useState<{ code: string; title?: string } | null>(null);
  const [saving, setSaving]   = useState(false);

  const fetchData = useCallback(async () => {
    if (!userId) { setLoading(false); return; }
    try {
      const [a, t] = await Promise.all([
        getAudit(userId).catch(() => null),
        getTimeline(userId).catch(() => null),
      ]);
      setAudit(a);
      setTimeline(t);
    } finally {
      setLoading(false);
      setRefreshing(false);
    }
  }, [userId]);

  useFocusEffect(useCallback(() => { fetchData(); }, [fetchData]));
  const onRefresh = useCallback(() => { setRefreshing(true); fetchData(); }, [fetchData]);

  // Swap/drop for in-progress (registered) classes, straight from the cards.
  const { openMenu: openInProgressMenu, modal: inProgressModal } = useInProgressEditor(userId, fetchData);

  const { modal: graduationModal, noteMove } = useGraduationPrompt({
    userId, timeline, blocked: !!editing || !!substituting, onChanged: fetchData,
  });

  // Class-selector mutations: write, re-pull so the plan reflows (the modal
  // stays on-screen, so useFocusEffect won't refire — refetch explicitly).
  const applyChoice = useCallback(async (payload: ChoicePayload) => {
    if (!userId) return;
    setSaving(true);
    if (editing) noteMove(editing.course, editing.term, payload);
    try {
      await putChoice(userId, payload);
      await fetchData();
      setEditing(null);
    } catch { /* keep modal open on failure */ }
    finally { setSaving(false); }
  }, [userId, fetchData, editing, noteMove]);

  // "I already took a class that counts for this" — swap the class selector for
  // the substitution picker (one modal on screen at a time).
  const openSubstitute = useCallback((code: string, title?: string) => {
    setEditing(null);
    setSubstituting({ code, title });
  }, []);

  const clearChoice = useCallback(async (slotKey: string) => {
    if (!userId) return;
    setSaving(true);
    try {
      await deleteChoice(userId, slotKey);
      await fetchData();
      setEditing(null);
    } catch { /* keep modal open on failure */ }
    finally { setSaving(false); }
  }, [userId, fetchData]);

  if (loading) {
    return (
      <SafeAreaView style={{ flex: 1, backgroundColor: "#f8fafc" }} edges={["top", "left", "right"]}>
        <NavHeader />
        <View style={{ flex: 1, alignItems: "center", justifyContent: "center" }}>
          <ActivityIndicator size="large" color="#1a3a6b" />
        </View>
      </SafeAreaView>
    );
  }

  // ── State detection ───────────────────────────────────────────────────────
  const hasMajor      = !!(audit?.major);
  const hasTranscript = !!(audit?.self_reported || (audit?.transcript_credits && audit.transcript_credits > 0));

  // State 1 — no major
  if (!hasMajor) {
    return (
      <SafeAreaView style={{ flex: 1, backgroundColor: "#f8fafc" }} edges={["top", "left", "right"]}>
        <NavHeader />
        <WelcomeState />
      </SafeAreaView>
    );
  }

  // State 2 & 3 — major picked (with or without transcript)
  const currentSem = timeline?.semesters.find((s) => s.status === "current") ?? null;
  const nextSem    = timeline?.semesters.find((s) => s.status === "upcoming") ?? null;
  const upcoming   = timeline?.semesters.filter((s) => s.status === "upcoming") ?? [];
  const gradLabel  = upcoming.length > 0 ? upcoming[upcoming.length - 1].label : null;

  return (
    <SafeAreaView style={{ flex: 1, backgroundColor: "#f8fafc" }} edges={["top", "left", "right"]}>
      <NavHeader />
      <ScrollView
        contentContainerStyle={{ paddingHorizontal: 16, paddingTop: 8, paddingBottom: 48 }}
        showsVerticalScrollIndicator={false}
        refreshControl={
          <RefreshControl refreshing={refreshing} onRefresh={onRefresh} tintColor="#1a3a6b" />
        }
      >
        <Text style={{
          color: "#1a3a6b", fontSize: 24, fontWeight: "900",
          marginBottom: 16, marginTop: 10, letterSpacing: -0.5,
        }}>
          {greeting(name)}
        </Text>

        {hasTranscript && timeline?.transcript_stale ? (
          <StaleTranscriptBanner stale={timeline.transcript_stale} selfReported={!!timeline.self_reported} />
        ) : null}

        {hasTranscript && currentSem ? (
          <CurrentSemesterStrip
            semester={currentSem}
            credits={audit!.transcript_credits}
            // A projected semester holds plan slots, not registered classes.
            onEditInProgress={currentSem.projected ? undefined : openInProgressMenu}
          />
        ) : !hasTranscript ? (
          <NoTranscriptBanner />
        ) : null}

        {nextSem ? (
          <RegistrationSection
            semester={nextSem}
            audit={audit!}
            onEditCourse={(course, term, label) =>
              course.needs_focus
                ? openFocusPicker(router, "home")
                : setEditing({ course, term, label })
            }
            onEditInProgress={openInProgressMenu}
          />
        ) : (
          <AllDoneCard gradLabel={gradLabel} />
        )}
      </ScrollView>

      <SubstitutionModal
        visible={!!substituting}
        requirementCode={substituting?.code ?? null}
        requirementTitle={substituting?.title}
        onSaved={fetchData}
        onClose={() => setSubstituting(null)}
      />

      <CoursePickerModal
        visible={!!editing}
        course={editing?.course ?? null}
        term={editing?.term ?? ""}
        termLabel={editing?.label ?? ""}
        busy={saving}
        onApply={applyChoice}
        onClear={clearChoice}
        onSubstitute={openSubstitute}
        onClose={() => setEditing(null)}
      />
      {inProgressModal}
      {graduationModal}
    </SafeAreaView>
  );
}
