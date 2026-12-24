import React, { useEffect, useState, useCallback, useRef } from "react";
import {
  View,
  Text,
  ScrollView,
  TouchableOpacity,
  ActivityIndicator,
  RefreshControl,
  Dimensions,
} from "react-native";
import { SafeAreaView } from "react-native-safe-area-context";
import { useFocusEffect, useRouter } from "expo-router";
import { NavHeader } from "../../components/NavHeader";
import { CoursePickerModal } from "../../components/CoursePickerModal";
import { SubstitutionModal } from "../../components/SubstitutionModal";
import { CredentialRequirementModal } from "../../components/CredentialRequirementModal";
import { useAuth } from "../../context/AuthContext";
import { getTimeline, type TimelineCourse, type Semester, type TimelineData } from "../../services/timelineService";
import { putChoice, deleteChoice, type ChoicePayload } from "../../services/userChoicesService";
import { useInProgressEditor } from "../../components/InProgressEditor";
import { FullTimeNotice, lateBy, useGraduationPrompt } from "../../components/GraduationPrompt";
import { openFocusPicker } from "../../components/ApplicationFocusCard";

// ── Helpers ───────────────────────────────────────────────────────────────────

function getAcademicYearIndex(term: string, firstFaYear: number): number {
  if (term === "Transfer") return -1;
  const [season, yearStr] = term.split(" ");
  const year = parseInt(yearStr, 10);
  if (season === "FA") return year - firstFaYear + 1;
  if (season === "SP") return year - firstFaYear;
  return year - firstFaYear;
}

// ── Bracket types & helpers ───────────────────────────────────────────────────

type BracketRole = "start" | "middle" | "end" | "single" | "none";

interface BracketInfo {
  role:        BracketRole;
  label:       string;   // set only on start/single
  spanWidthPx: number;   // pixel width of full bracket (start/single only)
}

const BRACKET_LINE_H  = 2;
const BRACKET_TICK_H  = 12;
const BRACKET_LABEL_H = 14;
const BRACKET_CELL_H  = BRACKET_LABEL_H + BRACKET_LINE_H + BRACKET_TICK_H; // 28 px

function getBracketLabel(idx: number): string {
  if (idx === 1) return "Freshman";
  if (idx === 2) return "Sophomore";
  if (idx === 3) return "Junior";
  if (idx === 4) return "Senior";
  if (idx >= 5)  return `${idx}th Year`;
  return "";
}

function computeBracketInfo(semesters: Semester[], firstFaYear: number): BracketInfo[] {
  const result: BracketInfo[] = semesters.map(() => ({ role: "none", label: "", spanWidthPx: 0 }));

  // Group FA/SP semesters by academic year index (Transfer + SU excluded)
  const yearGroups = new Map<number, number[]>(); // yearIdx → [semesterIndex, ...]
  for (let i = 0; i < semesters.length; i++) {
    const sem = semesters[i];
    if (sem.term === "Transfer") continue;
    const season = sem.term.split(" ")[0];
    if (season === "SU") continue;
    const idx = firstFaYear === Infinity ? 0 : getAcademicYearIndex(sem.term, firstFaYear);
    if (idx <= 0) continue;
    const group = yearGroups.get(idx) ?? [];
    group.push(i);
    yearGroups.set(idx, group);
  }

  for (const [idx, positions] of yearGroups) {
    const label        = getBracketLabel(idx);
    const n            = positions.length;
    // span in px: from center of first node to center of last node
    const spanWidthPx  = (positions[n - 1] - positions[0]) * NODE_TOTAL;

    if (n === 1) {
      result[positions[0]] = { role: "single", label, spanWidthPx: 0 };
    } else {
      result[positions[0]]     = { role: "start",  label, spanWidthPx };
      for (let i = 1; i < n - 1; i++) {
        result[positions[i]]   = { role: "middle", label: "", spanWidthPx: 0 };
      }
      result[positions[n - 1]] = { role: "end",    label: "", spanWidthPx: 0 };
    }
  }

  return result;
}

// ── Bracket cell ──────────────────────────────────────────────────────────────

function BracketCell({ info }: { info: BracketInfo }) {
  const { role, label, spanWidthPx } = info;
  if (role === "none") return <View style={{ width: NODE_TOTAL, height: BRACKET_CELL_H }} />;

  const centerX   = NODE_W / 2;   // 44 px — center of node within slot
  const lineColor = "#cbd5e1";

  // Horizontal line sits just below the label; ticks hang DOWN from it
  const lineTop = BRACKET_LABEL_H;
  // Ticks start AT the same Y as the line so they overlap → no seam at corner
  const tickTop = BRACKET_LABEL_H;

  // Horizontal line left/right bounds.
  // For end/single: extend the line UNDER the tick (centerX → centerX + LINE_H)
  // so the corner pixel is always covered.
  const lineLeft  = (role === "end"   || role === "middle") ? 0
                  : centerX;
  const lineRight = (role === "start" || role === "middle") ? 0
                  : (role === "end")    ? NODE_TOTAL - centerX - BRACKET_LINE_H
                  : NODE_TOTAL - centerX;  // single: zero-width (just the tick)

  return (
    <View style={{ width: NODE_TOTAL, height: BRACKET_CELL_H }}>
      {/* Year label — centered over full bracket span, or over the tick for single */}
      {label ? (
        <Text
          numberOfLines={1}
          style={{
            position:      "absolute",
            left:          role === "single" ? centerX - 40 : centerX,
            width:         role === "single" ? 80 : Math.max(spanWidthPx, 70),
            top:           0,
            textAlign:     "center",
            fontSize:      10,
            fontWeight:    "700",
            color:         "#94a3b8",
            letterSpacing: 0.8,
            textTransform: "uppercase",
          }}
        >
          {label}
        </Text>
      ) : null}

      {/* Horizontal bracket line */}
      <View style={{
        position:        "absolute",
        left:            lineLeft,
        right:           lineRight,
        top:             lineTop,
        height:          BRACKET_LINE_H,
        backgroundColor: lineColor,
      }} />

      {/* Left cap — overlaps line top so corner is seamless (start / single) */}
      {(role === "start" || role === "single") && (
        <View style={{
          position:        "absolute",
          left:            centerX,
          top:             tickTop,
          width:           BRACKET_LINE_H,
          height:          BRACKET_LINE_H + BRACKET_TICK_H,
          backgroundColor: lineColor,
        }} />
      )}

      {/* Right cap — overlaps line top so corner is seamless (end / single) */}
      {(role === "end" || role === "single") && (
        <View style={{
          position:        "absolute",
          left:            centerX,
          top:             tickTop,
          width:           BRACKET_LINE_H,
          height:          BRACKET_LINE_H + BRACKET_TICK_H,
          backgroundColor: lineColor,
        }} />
      )}
    </View>
  );
}

// ── Map pin ───────────────────────────────────────────────────────────────────

function MapPin() {
  const COLOR = "#E8C84B";
  return (
    <View style={{ alignItems: "center" }}>
      <View style={{
        width: 22, height: 22, borderRadius: 11,
        backgroundColor: COLOR,
        alignItems: "center", justifyContent: "center",
        shadowColor: COLOR, shadowOffset: { width: 0, height: 2 },
        shadowOpacity: 0.5, shadowRadius: 4, elevation: 4,
      }}>
        <View style={{ width: 7, height: 7, borderRadius: 3.5, backgroundColor: "#1a3a6b" }} />
      </View>
      <View style={{
        width: 0, height: 0,
        borderLeftWidth: 6,  borderLeftColor:  "transparent",
        borderRightWidth: 6, borderRightColor: "transparent",
        borderTopWidth: 9,   borderTopColor:   COLOR,
        marginTop: -1,
      }} />
    </View>
  );
}

// ── Timeline node ─────────────────────────────────────────────────────────────

const NODE_W      = 88;
const CONNECTOR_W = 28;
const NODE_TOTAL  = NODE_W + CONNECTOR_W; // 116 px per slot
const TIMELINE_PAD_H = 24; // must match the ScrollView contentContainerStyle paddingHorizontal

const LABEL_H        = 34;
const LABEL_MB       = 6;
const CIRCLE_BOX     = 32;
const CIRCLE_CENTER_Y = LABEL_H + LABEL_MB + CIRCLE_BOX / 2; // 56

function TimelineNode({
  semester,
  selected,
  onPress,
  isLast,
}: {
  semester: Semester;
  selected: boolean;
  onPress: () => void;
  isLast: boolean;
}) {
  const isTransfer  = semester.term === "Transfer";
  const parts       = semester.label.split(" ");
  const season      = isTransfer ? "XFER" : (parts[0] ?? "");
  const year        = isTransfer ? ""     : (parts[1] ?? "");
  const isCompleted = semester.status === "completed";
  const isCurrent   = semester.status === "current";
  const isUpcoming  = semester.status === "upcoming";

  const circleSize = selected ? 28 : 20;

  // Completed → navy fill; Current → gold; Upcoming → white with navy border; Selected → navy
  const circleBg =
    isCurrent   ? "#E8C84B" :
    isUpcoming  ? "#ffffff" :
    (isCompleted || selected) ? "#1a3a6b" :
    "#ffffff";

  const circleBorder =
    isCurrent   ? "#E8C84B" :
    isUpcoming  ? "#1a3a6b" :
    (isCompleted || selected) ? "#1a3a6b" :
    "#d1d5db";

  const textColor = selected ? "#1a3a6b" : (isCompleted || isCurrent) ? "#374151" : "#1a3a6b";

  const lineColor =
    isCompleted ? "#1a3a6b" :
    isCurrent   ? "#E8C84B" :
    "#1a3a6b";   // upcoming connector also navy so it's visible

  const LINE_H = 3;

  return (
    <View style={{ flexDirection: "row", alignItems: "flex-start" }}>
      <TouchableOpacity
        onPress={onPress}
        activeOpacity={0.7}
        style={{ alignItems: "center", width: NODE_W }}
      >
        <View style={{ height: LABEL_H, justifyContent: "flex-end", alignItems: "center", marginBottom: LABEL_MB }}>
          {isCurrent ? <MapPin /> : null}
        </View>

        <View style={{ width: CIRCLE_BOX, height: CIRCLE_BOX, alignItems: "center", justifyContent: "center" }}>
          <View style={{
            width: circleSize, height: circleSize, borderRadius: circleSize / 2,
            backgroundColor: circleBg,
            borderWidth: 2.5, borderColor: circleBorder,
            alignItems: "center", justifyContent: "center",
          }}>
            {selected && (
              <View style={{ width: 9, height: 9, borderRadius: 4.5, backgroundColor: isUpcoming ? "#1a3a6b" : "#ffffff" }} />
            )}
          </View>
        </View>

        <Text style={{ marginTop: 7, fontSize: 13, fontWeight: "600", color: textColor }}>
          {season}
        </Text>
        <Text style={{ fontSize: 12, color: selected ? "#2a5298" : isUpcoming ? "#1a3a6b" : "#9ca3af", marginTop: 1 }}>
          {year}
        </Text>
      </TouchableOpacity>

      {!isLast && (
        <View style={{
          width: CONNECTOR_W,
          height: LINE_H,
          backgroundColor: lineColor,
          borderRadius: LINE_H / 2,
          marginTop: CIRCLE_CENTER_Y - LINE_H / 2,
          opacity: isUpcoming ? 0.3 : 1,
        }} />
      )}
    </View>
  );
}

// ── Pool dropdown row ─────────────────────────────────────────────────────────

function PoolDropdownRow({ course, onEdit }: { course: TimelineCourse; onEdit?: (course: TimelineCourse) => void }) {
  const [expanded, setExpanded] = useState(false);
  const poolCourses = course.pool_courses ?? [];
  const needed      = course.pool_needed_credits ?? course.pool_needed_courses ?? 0;
  const unit        = course.pool_needed_credits != null ? "cr" : "courses";
  // A bounded pool is a decision, not just a reading list: tapping any listed
  // course opens the picker so the student can lock in the one they'll take.
  const selectable  = !!onEdit && !!course.slot_key && course.status === "missing";

  return (
    <View className="mb-1.5">
      <TouchableOpacity
        onPress={() => setExpanded(e => !e)}
        activeOpacity={0.7}
        style={{
          flexDirection: "row", alignItems: "center",
          paddingHorizontal: 16, paddingVertical: 12,
          backgroundColor: "#f8fafc",
          borderRadius: 12, borderWidth: 1, borderColor: "#e2e8f0",
        }}
      >
        <Text style={{ fontSize: 13, color: "#94a3b8", marginRight: 10 }}>
          {expanded ? "▾" : "▸"}
        </Text>
        <View style={{ flex: 1 }}>
          <Text style={{ fontSize: 13, fontWeight: "600", color: "#374151" }}>
            Elective Pool — Pick {needed} {unit}
          </Text>
          <Text style={{ fontSize: 11, color: "#94a3b8", marginTop: 2 }} numberOfLines={1}>
            {course.course_code}
          </Text>
        </View>
        {selectable ? (
          <View style={{
            marginLeft: 8, paddingHorizontal: 8, paddingVertical: 2, borderRadius: 999,
            backgroundColor: "#eff6ff", borderWidth: 1, borderColor: "#dbeafe",
          }}>
            <Text style={{ fontSize: 11, fontWeight: "600", color: "#1a3a6b" }}>Choose ›</Text>
          </View>
        ) : (
          <Text style={{ fontSize: 11, color: "#cbd5e1" }}>{poolCourses.length} options</Text>
        )}
      </TouchableOpacity>

      {expanded && (
        <View style={{
          marginTop: 2, marginLeft: 12,
          borderLeftWidth: 2, borderLeftColor: "#e2e8f0",
          paddingLeft: 12,
        }}>
          {poolCourses.map((c, i) => (
            <TouchableOpacity
              key={i}
              activeOpacity={selectable ? 0.7 : 1}
              onPress={selectable ? () => onEdit!(course) : undefined}
              style={{
                flexDirection: "row", alignItems: "center",
                paddingVertical: 8,
                borderBottomWidth: i < poolCourses.length - 1 ? 1 : 0,
                borderBottomColor: "#f1f5f9",
              }}
            >
              <Text style={{ color: "#cbd5e1", fontSize: 14, marginRight: 8 }}>◦</Text>
              <View style={{ flex: 1 }}>
                <Text style={{ fontSize: 13, fontWeight: "600", color: "#475569" }}>
                  {c.course_code}
                </Text>
                {c.course_title ? (
                  <Text style={{ fontSize: 11, color: "#94a3b8", marginTop: 1 }} numberOfLines={1}>
                    {c.course_title}
                  </Text>
                ) : null}
              </View>
              <Text style={{ fontSize: 11, color: "#94a3b8", marginLeft: 8 }}>{c.credits} cr</Text>
            </TouchableOpacity>
          ))}
        </View>
      )}
    </View>
  );
}

// ── Course row ────────────────────────────────────────────────────────────────

/**
 * Marks a course that a declared minor / certificate put in the plan, so a student
 * can see why a course they didn't expect from their major is there.
 */
function CredentialChip({ course }: { course: TimelineCourse }) {
  if (!course.credential_short) return null;
  // The program name carries its own kind ("Art, Minor" / "Earth Sustainability,
  // Certificate"), so read it from there rather than assuming "minor".
  const kind = /certificate/i.test(course.credential ?? "") ? "certificate" : "minor";
  return (
    <View className="self-start mt-1 px-2 py-0.5 rounded-full bg-violet-50 border border-violet-100">
      <Text className="text-[10px] font-semibold text-violet-700">
        {course.credential_short} {kind}
      </Text>
    </View>
  );
}

function CourseRow({ course, onEdit, onEditInProgress }: { course: TimelineCourse; onEdit?: (course: TimelineCourse) => void; onEditInProgress?: (course: TimelineCourse) => void }) {
  const router = useRouter();
  const config = {
    done:        { dot: "✓", dotColor: "text-done",     textColor: "text-gray-800", bg: "bg-green-50" },
    in_progress: { dot: "→", dotColor: "text-progress", textColor: "text-gray-800", bg: "bg-amber-50" },
    missing:     { dot: "○", dotColor: "text-gray-300", textColor: "text-gray-400", bg: "bg-white" },
  }[course.status] ?? { dot: "○", dotColor: "text-gray-300", textColor: "text-gray-400", bg: "bg-white" };

  // Pool entries
  if (course.is_pool) {
    // Small named pool (e.g. option-specific courses) → expandable dropdown
    if (course.pool_courses && course.pool_courses.length > 0) {
      return <PoolDropdownRow course={course} onEdit={onEdit} />;
    }

    // Gen Ed multi-category or large pool summary → flat display
    const cats = course.gen_ed_categories;
    // Business breadth is an un-anchored Smeal pool with no course list (PSU
    // points to the Smeal website), so give it a directional subtitle instead of
    // the opaque "Choose N credit(s)" placeholder.
    const isBreadth = course.pool_ref === "business_breadth";
    // Searchable gen-ed slots are actionable: long-press / tap the chip to search
    // for a course to fill the category.
    // An adviser-defined credential requirement is actionable too, but it has no
    // options and nothing to search — tapping it opens the confirm screen instead.
    const poolActionable = !!onEdit && !!course.slot_key && course.status === "missing"
      && (!!course.searchable || (course.options?.length ?? 0) > 1
          || !!course.needs_confirmation || !!course.needs_focus);
    return (
      <TouchableOpacity
        activeOpacity={poolActionable ? 0.7 : 1}
        onPress={poolActionable ? () => onEdit!(course) : undefined}
        onLongPress={poolActionable ? () => onEdit!(course) : undefined}
        delayLongPress={250}
        className={`flex-row items-start px-4 py-3 mb-1.5 rounded-xl border border-gray-100 ${config.bg}`}
      >
        <Text className={`w-5 text-center text-sm font-bold mt-0.5 ${config.dotColor}`}>{config.dot}</Text>
        <View className="flex-1 ml-3">
          <Text className={`text-sm font-semibold ${config.textColor}`}>
            {cats && cats.length === 1
              ? `Gen Ed — ${cats[0]}`
              : cats && cats.length > 1
              ? "Gen Ed Elective"
              : course.course_code}
          </Text>
          {cats && cats.length > 1 && cats.map((cat, i) => (
            <Text key={i} className="text-gray-400 text-xs mt-0.5">{cat}</Text>
          ))}
          {isBreadth ? (
            <Text className="text-gray-400 text-xs mt-0.5">
              One 6-cr two-piece sequence from a single business area
            </Text>
          ) : !cats && course.course_title ? (
            <Text className="text-gray-400 text-xs mt-0.5">{course.course_title}</Text>
          ) : null}
          <CredentialChip course={course} />
        </View>
        {poolActionable ? (
          <View className="ml-2 mt-0.5 flex-row items-center bg-blue-50 px-2 py-0.5 rounded-full border border-blue-100">
            <Text className="text-navy text-xs font-semibold">Choose ›</Text>
          </View>
        ) : null}
      </TouchableOpacity>
    );
  }

  const pairCodes = course.course_code.includes(" or ")
    ? course.course_code.split(" or ").map((s) => s.trim())
    : null;

  // A future slot the student can choose/pin: it carries a stable slot_key.
  const actionable = !!onEdit && !!course.slot_key && course.status === "missing";
  const hasSwap    = (course.options?.length ?? 0) > 1;
  // An in-progress (registered) class the student can swap or drop.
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
      activeOpacity={0.7}
      onPress={handlePress}
      onLongPress={
        actionable ? () => onEdit!(course)
        : inProgressEditable ? () => onEditInProgress!(course)
        : undefined
      }
      delayLongPress={250}
      className={`flex-row items-center px-4 py-3 mb-1.5 rounded-xl border border-gray-100 ${config.bg}`}
    >
      <Text className={`w-5 text-center text-sm font-bold ${config.dotColor}`}>{config.dot}</Text>
      <View className="flex-1 ml-3">
        <View className="flex-row items-center">
          {course.pinned ? <Text className="text-xs mr-1">📌</Text> : null}
          <Text className={`text-sm font-semibold ${config.textColor}`}>{course.course_code}</Text>
          {course.course_title ? (
            <Text className={`text-[13px] font-medium ml-1.5 flex-1 ${config.textColor}`} numberOfLines={1}>{`- ${course.course_title}`}</Text>
          ) : null}
        </View>
        <Text className="text-gray-500 text-xs mt-0.5">Tap for course details ›</Text>
        <CredentialChip course={course} />
      </View>
      <View className="ml-3 items-end justify-center">
        {course.grade ? (
          <Text className="text-gray-600 text-sm font-bold">{course.grade}</Text>
        ) : course.credits_earned > 0 ? (
          <Text className="text-gray-400 text-xs">{course.credits_earned} cr</Text>
        ) : null}
        {actionable ? (
          <TouchableOpacity
            onPress={() => onEdit!(course)}
            hitSlop={{ top: 8, bottom: 8, left: 8, right: 8 }}
            className="mt-1 flex-row items-center bg-blue-50 px-2 py-0.5 rounded-full border border-blue-100"
          >
            <Text className="text-navy text-xs font-semibold">
              {hasSwap ? `${course.options!.length} options` : "Edit"}
            </Text>
            <Text className="text-navy text-xs"> ›</Text>
          </TouchableOpacity>
        ) : inProgressEditable ? (
          <TouchableOpacity
            onPress={() => onEditInProgress!(course)}
            hitSlop={{ top: 8, bottom: 8, left: 8, right: 8 }}
            className="mt-1 flex-row items-center bg-amber-50 px-2 py-0.5 rounded-full border border-amber-100"
          >
            <Text className="text-progress text-xs font-semibold">Edit</Text>
            <Text className="text-progress text-xs"> ›</Text>
          </TouchableOpacity>
        ) : null}
      </View>
    </TouchableOpacity>
  );
}

// ── Content panel ─────────────────────────────────────────────────────────────

function ContentPanel({
  semester,
  refreshing,
  onRefresh,
  onEditCourse,
  onEditInProgress,
}: {
  semester: Semester;
  refreshing: boolean;
  onRefresh: () => void;
  onEditCourse?: (course: TimelineCourse, term: string, termLabel: string) => void;
  onEditInProgress?: (course: TimelineCourse) => void;
}) {
  const isCurrent  = semester.status === "current";
  const isUpcoming = semester.status === "upcoming";

  const statusLabel = isCurrent && semester.projected
    ? "Planned · update your classes to see what you're taking"
    : isCurrent
    ? "In Progress"
    : semester.awaiting_grades
    ? "Awaiting grades"
    : isUpcoming
    ? "Recommended"
    : `${semester.credits} credits earned`;

  const statusColor = isCurrent || semester.awaiting_grades ? "text-progress" : isUpcoming ? "text-navy" : "text-done";

  return (
    <View className="flex-1">
      <View className="px-5 pt-4 pb-3 border-b border-gray-100 flex-row items-center justify-between">
        <View>
          <Text className="text-navy font-bold text-lg">{semester.label}</Text>
          <Text className={`text-xs font-semibold mt-0.5 ${statusColor}`}>{statusLabel}</Text>
        </View>
        {isUpcoming && (
          <View className="bg-blue-50 px-3 py-1 rounded-full border border-blue-100">
            <Text className="text-navy text-xs font-semibold">~{semester.credits} cr</Text>
          </View>
        )}
      </View>

      <ScrollView
        className="flex-1"
        contentContainerStyle={{ padding: 16, paddingBottom: 40 }}
        showsVerticalScrollIndicator={false}
        refreshControl={
          <RefreshControl refreshing={refreshing} onRefresh={onRefresh} tintColor="#1a3a6b" />
        }
      >
        {isUpcoming && semester.below_full_time ? (
          <FullTimeNotice credits={semester.credits} {...semester.below_full_time} />
        ) : null}
        {semester.courses.length === 0 ? (
          <Text className="text-gray-300 text-center mt-6">No courses recorded</Text>
        ) : (
          semester.courses.map((c, i) => (
            <CourseRow
              key={`${c.course_code}_${i}`}
              course={c}
              onEdit={
                isUpcoming && onEditCourse
                  ? (course) => onEditCourse(course, semester.term, semester.label)
                  : undefined
              }
              onEditInProgress={isCurrent && !semester.projected ? onEditInProgress : undefined}
            />
          ))
        )}
      </ScrollView>
    </View>
  );
}

// ── Main screen ───────────────────────────────────────────────────────────────

export default function TimelineScreen() {
  const [data, setData]             = useState<TimelineData | null>(null);
  const [loading, setLoading]       = useState(true);
  const [error, setError]           = useState<string | null>(null);
  const [refreshing, setRefreshing] = useState(false);
  const [selectedTerm, setSelectedTerm] = useState<string | null>(null);
  const [editing, setEditing] = useState<{ course: TimelineCourse; term: string; label: string } | null>(null);
  // Adviser-defined credential requirement being confirmed (a different modal:
  // there is no course list to pick from, only the student's own transcript).
  const [confirming, setConfirming] = useState<TimelineCourse | null>(null);
  const [substituting, setSubstituting] = useState<{ code: string; title?: string } | null>(null);
  const [saving, setSaving] = useState(false);
  const { userId } = useAuth();
  const router = useRouter();
  const timelineScrollRef = useRef<ScrollView>(null);
  const timelineViewportW = useRef(0);
  const timelineContentW  = useRef(0);

  // Scroll the strip so dot `index` sits centered in the viewport; near the
  // edges the clamp leaves it as close to center as the content allows.
  const centerOnDot = useCallback((index: number) => {
    if (index < 0) return;
    const viewportW = timelineViewportW.current || Dimensions.get("window").width;
    const dotCenter = TIMELINE_PAD_H + index * NODE_TOTAL + NODE_W / 2;
    const maxX = timelineContentW.current > 0
      ? Math.max(0, timelineContentW.current - viewportW)
      : Infinity; // not measured yet — native scrollTo clamps to bounds anyway
    const x = Math.min(Math.max(0, dotCenter - viewportW / 2), maxX);
    timelineScrollRef.current?.scrollTo({ x, animated: true });
  }, []);

  const fetchTimeline = useCallback(async () => {
    if (!userId) { setLoading(false); return; }
    try {
      const timeline = await getTimeline(userId);
      setData(prev => {
        const isFirstLoad = prev === null;

        // Auto-select term: current → last completed → first semester
        const cur  = timeline.semesters.find((s) => s.status === "current");
        const last = timeline.semesters.filter((s) => s.status === "completed").at(-1);
        const defaultTerm = cur?.term ?? last?.term ?? timeline.semesters[0]?.term ?? null;

        setSelectedTerm(existing => {
          // Keep the user's selection if it still exists in the refreshed data
          if (existing && timeline.semesters.some((s) => s.term === existing)) return existing;
          return defaultTerm;
        });

        // Only auto-scroll on first load
        if (isFirstLoad && defaultTerm) {
          const idx = timeline.semesters.findIndex((s) => s.term === defaultTerm);
          if (idx >= 0) {
            setTimeout(() => centerOnDot(idx), 300);
          }
        }

        return timeline;
      });
      setError(null);
    } catch (e: any) {
      const detail = e?.response?.data?.detail;
      setError(typeof detail === "string" ? detail : "Could not load timeline. Is the backend running?");
    } finally {
      setLoading(false);
      setRefreshing(false);
    }
  }, [userId, centerOnDot]);

  // Fetch on mount and whenever userId changes (handles async AsyncStorage load)
  useEffect(() => { fetchTimeline(); }, [fetchTimeline]);
  // Re-fetch whenever this screen gains focus (after upload, major change, etc.)
  useFocusEffect(useCallback(() => { fetchTimeline(); }, [fetchTimeline]));

  const onRefresh = useCallback(() => { setRefreshing(true); fetchTimeline(); }, [fetchTimeline]);

  // Swap/drop for in-progress (registered) classes, straight from the cards.
  const { openMenu: openInProgressMenu, modal: inProgressModal } = useInProgressEditor(userId, fetchTimeline);

  const { modal: graduationModal, noteMove, reopen: reopenGraduation } = useGraduationPrompt({
    userId, timeline: data, blocked: !!editing || !!substituting || !!confirming, onChanged: fetchTimeline,
  });

  // Class-selector mutations: write, then re-pull so the plan reflows. The modal
  // stays on-screen (no navigation), so useFocusEffect won't fire — refetch here.
  const applyChoice = useCallback(async (payload: ChoicePayload) => {
    if (!userId) return;
    setSaving(true);
    if (editing) noteMove(editing.course, editing.term, payload);
    try {
      await putChoice(userId, payload);
      await fetchTimeline();
      setEditing(null);
    } catch { /* leave the modal open so the user can retry */ }
    finally { setSaving(false); }
  }, [userId, fetchTimeline, editing, noteMove]);

  // "I already took a class that counts for this" — hand the requirement off to
  // the substitution picker. Closing the class selector first keeps one modal
  // on screen at a time.
  const openSubstitute = useCallback((code: string, title?: string) => {
    setEditing(null);
    setSubstituting({ code, title });
  }, []);

  const clearChoice = useCallback(async (slotKey: string) => {
    if (!userId) return;
    setSaving(true);
    try {
      await deleteChoice(userId, slotKey);
      await fetchTimeline();
      setEditing(null);
    } catch { /* keep modal open on failure */ }
    finally { setSaving(false); }
  }, [userId, fetchTimeline]);

  // ── Loading ──────────────────────────────────────────────────────────────
  if (loading) {
    return (
      <SafeAreaView className="flex-1 bg-white items-center justify-center" edges={["top","left","right"]}>
        <ActivityIndicator size="large" color="#1a3a6b" />
        <Text className="text-gray-400 mt-3 text-sm">Loading timeline…</Text>
      </SafeAreaView>
    );
  }

  // ── Error ────────────────────────────────────────────────────────────────
  if (error) {
    return (
      <SafeAreaView className="flex-1 bg-white" edges={["top","left","right"]}>
        <NavHeader />
        <View className="flex-1 items-center justify-center px-8">
          <Text className="text-gray-800 text-center font-semibold mb-6">{error}</Text>
          <TouchableOpacity onPress={fetchTimeline} className="bg-navy px-6 py-3 rounded-xl">
            <Text className="text-white font-bold">Retry</Text>
          </TouchableOpacity>
        </View>
      </SafeAreaView>
    );
  }

  if (!data) return null;

  const creditPct        = Math.min(100, Math.round((data.transcript_credits / 120) * 100));
  const selectedSemester = data.semesters.find((s) => s.term === selectedTerm);

  const firstFaYear = data.semesters
    .filter((s) => s.term.startsWith("FA"))
    .reduce((min, s) => Math.min(min, parseInt(s.term.split(" ")[1], 10)), Infinity);

  const bracketInfos = computeBracketInfo(data.semesters, firstFaYear);

  return (
    <SafeAreaView className="flex-1 bg-white" edges={["top","left","right"]}>
      <View className="flex-1">
        <NavHeader subtitle={data.major} />

        {/* Credit progress strip */}
        <View className="px-5 pt-4 pb-3 bg-white border-b border-gray-100">
          <View className="flex-row items-end justify-between mb-2">
            <View>
              <Text className="text-navy font-bold text-2xl">{data.transcript_credits}</Text>
              <Text className="text-gray-400 text-xs">credits earned</Text>
            </View>
            <Text className="text-gray-400 text-xs mb-1">{creditPct}% of 120</Text>
            <View className="items-end">
              <Text className="text-navy font-bold text-2xl">{120 - data.transcript_credits}</Text>
              <Text className="text-gray-400 text-xs">remaining</Text>
            </View>
          </View>
          <View className="h-1.5 bg-gray-100 rounded-full overflow-hidden">
            <View className="h-full bg-navy rounded-full" style={{ width: `${creditPct}%` }} />
          </View>
          {data.graduation?.on_time === false && (
            <TouchableOpacity onPress={reopenGraduation} activeOpacity={0.7} hitSlop={{ top: 6, bottom: 6 }}>
              <Text style={{ color: "#b45309", fontSize: 12, fontWeight: "600", marginTop: 8 }}>
                Finishes {data.graduation.label}, {lateBy(data.graduation)}. See options ›
              </Text>
            </TouchableOpacity>
          )}
          {data.self_reported && (
            <Text style={{ color: "#94a3b8", fontSize: 11, marginTop: 6 }}>
              Based on classes you entered (self-reported)
            </Text>
          )}
        </View>

        {/* Horizontal timeline */}
        <View className="border-b border-gray-100 bg-white">
          <ScrollView
            ref={timelineScrollRef}
            horizontal
            showsHorizontalScrollIndicator={false}
            contentContainerStyle={{ paddingHorizontal: TIMELINE_PAD_H, paddingTop: 10, paddingBottom: 8 }}
            onLayout={(e) => { timelineViewportW.current = e.nativeEvent.layout.width; }}
            onContentSizeChange={(w) => { timelineContentW.current = w; }}
          >
            <View>
              {/* Bracket row — year grouping brackets above the dots */}
              <View style={{ flexDirection: "row" }}>
                {data.semesters.map((sem, i) => (
                  <BracketCell key={sem.term + "_b"} info={bracketInfos[i]} />
                ))}
              </View>

              {/* Nodes row */}
              <View style={{ flexDirection: "row", alignItems: "flex-start" }}>
                {data.semesters.map((sem, i) => (
                  <TimelineNode
                    key={sem.term}
                    semester={sem}
                    selected={sem.term === selectedTerm}
                    onPress={() => { setSelectedTerm(sem.term); centerOnDot(i); }}
                    isLast={i === data.semesters.length - 1}
                  />
                ))}
              </View>
            </View>
          </ScrollView>
        </View>

        {/* Content area */}
        {selectedSemester ? (
          <ContentPanel
            semester={selectedSemester}
            refreshing={refreshing}
            onRefresh={onRefresh}
            onEditCourse={(course, term, label) =>
              course.needs_focus
                ? openFocusPicker(router, "timeline")
                : course.needs_confirmation
                ? setConfirming(course)
                : setEditing({ course, term, label })
            }
            onEditInProgress={openInProgressMenu}
          />
        ) : (
          <View className="flex-1 items-center justify-center">
            <Text className="text-gray-300">Select a semester above</Text>
          </View>
        )}
      </View>

      <SubstitutionModal
        visible={!!substituting}
        requirementCode={substituting?.code ?? null}
        requirementTitle={substituting?.title}
        onSaved={fetchTimeline}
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

      <CredentialRequirementModal
        visible={!!confirming}
        program={confirming?.credential ?? null}
        requirementGroup={confirming?.course_code ?? null}
        requirementText={confirming?.course_title}
        threshold={confirming?.requirement_credits ?? confirming?.credits_earned ?? 0}
        onSaved={fetchTimeline}
        onClose={() => setConfirming(null)}
      />
      {inProgressModal}
      {graduationModal}
    </SafeAreaView>
  );
}
