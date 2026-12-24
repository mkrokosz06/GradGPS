import api from "./api";

export type PoolCourse = {
  course_code:  string;
  course_title: string;
  credits:      number;
};

export type SlotOption = {
  course_code:  string;
  course_title: string;
  credits:      number;
};

export type SlotKind = "course" | "choose_one" | "pool" | "gen_ed" | "elective";

export type TimelineCourse = {
  course_code:          string;
  course_title?:        string;
  grade:                string;
  credits_earned:       number;
  status:               "done" | "in_progress" | "missing";
  is_pool?:             boolean;
  gen_ed_categories?:   string[];
  pool_courses?:        PoolCourse[];
  pool_needed_credits?: number;
  pool_needed_courses?: number;
  pool_ref?:            string;
  // Class selector (present on actionable future slots).
  slot_key?:            string | null;
  slot_kind?:           SlotKind | null;
  options?:             SlotOption[] | null;
  chosen_code?:         string | null;
  pinned?:              boolean;
  pin_moved?:           boolean;
  /** Terms this slot may be pinned to without breaking a prerequisite or the
   *  Entrance to Major hold (always includes its own). Absent on older servers. */
  movable_terms?:       string[];
  searchable?:          boolean;
  // Set when the slot comes from a declared minor / certificate rather than the
  // major, so the card can say which one put it in the plan.
  credential?:          string | null;
  credential_short?:    string | null;
  // An adviser-defined credential requirement: shown in the bulletin's own words
  // and never auto-satisfied, so there is no course picker to offer.
  needs_confirmation?:  boolean;
  /** An Application Focus slot before the student has picked a focus area: it
   *  is not a course choice yet, so tapping it goes to the Account page's focus
   *  picker (see openFocusPicker). */
  needs_focus?:         boolean;
  /** The requirement's full size, so a partly-confirmed one can show "6 of 9". */
  requirement_credits?: number | null;
};

export type Semester = {
  term:    string;
  label:   string;
  status:  "completed" | "current" | "upcoming";
  credits: number;
  courses: TimelineCourse[];
  /** The transcript is from an earlier term: this term is over, its classes still read in progress. */
  awaiting_grades?: boolean;
  /** "current" from the plan, not the student's real classes (stale transcript). */
  projected?: boolean;
  /** Under 12 credits. The plan couldn't fill it, so the student is told. */
  below_full_time?: { minimum: number; needed: number };
};

/** A plan slot, with what saving a semester for it needs. */
export type SlotRef = {
  slot_key:      string;
  slot_kind:     SlotKind;
  /** How to name it in a sentence: "ETI 302", "a gen ed". */
  name:          string;
  chosen_course: string | null;
  course_code:   string;
  course_title:  string;
  is_pool:       boolean;
  term?:         string;   // summer suggestions only
  term_label?:   string;
};

/** When the plan finishes against senior spring. */
export type Graduation = {
  term:         string;
  label:        string;
  /** `null` when we can't tell the student's class year; never "late" then. */
  target:       string | null;
  target_label: string | null;
  /** Class year estimated from transfer credits. */
  estimated:    boolean;
  on_time:      boolean | null;
  // Only when late:
  terms_late?:  number;
  reason?:      { kind: "chain" | "credits" | "credential" | "pinned"; courses: string[];
                  /** Every run of classes too long for the time left. */
                  chains?: string[][]; pinned_label?: string };
  /** Summer classes that would bring the plan back on time. */
  summer?:      { label: string; graduates_label: string; with_internship: boolean; courses: SlotRef[] };
  /** The class whose chosen semester causes the delay. */
  unpin?:       SlotRef;
};

/** Set when the newest transcript term is behind today's term. */
export type TranscriptStale = {
  transcript_term: string;   // e.g. "FA 2026"
  current_term:    string;   // e.g. "SP 2027"
};

/** One requirement of the Entrance to Major gate: take any ONE branch in full.
 *  A branch is normally a single course, but PSU writes compound ones
 *  ("ACCTG 211 or (ACCTG 201 and ACCTG 202)") where every code is required. */
export type EntranceBranch = {
  codes:  string[];
  status: "done" | "in_progress" | "below_grade" | "partial" | "missing";
};

export type EntranceGroup = {
  branches: EntranceBranch[];
  status:   EntranceBranch["status"];
  /** Every code the gate lists for this group. */
  options:  string[];
  /** The timeline slot this group maps to. Absent once the group is satisfied —
   *  there is nothing left to schedule, so nothing to write against. */
  slot_key?:  string;
  slot_kind?: SlotKind;
  /** The subset of `options` this slot actually offers. Empty for a named
   *  single-course slot, which is still pinnable to a semester. */
  choosable?: string[];
};

export type EntranceToMajor = {
  /** `courses_met` means the COURSES are done — never that the student is in.
   *  `needs_confirmation` means PSU states something GradGPS cannot check. */
  status:             "courses_met" | "in_progress" | "not_started"
                      | "needs_confirmation" | "no_course_requirements";
  groups:             EntranceGroup[];
  groups_done:        number;
  groups_total:       number;
  remaining_courses:  string[];
  gpa_min:            number | null;
  gpa_candidates:     number[];
  min_grade:          string | null;
  semester_standing:  number | null;
  needs_confirmation: boolean;
  /** PSU's own wording for anything we could not check. Render verbatim. */
  notes:              string[];
  source_url:         string | null;
};

export type TimelineData = {
  major:              string;
  subplan:            string | null;
  transcript_credits: number;
  semesters:          Semester[];
  /** History was entered by the student, not parsed from a transcript. */
  self_reported?:     boolean;
  /** Absent when the transcript is up to date (and on older backends). */
  transcript_stale?:  TranscriptStale;
  /** Absent on older backends. */
  graduation?:        Graduation | null;
  /** `null` for the majors that publish no gate, and absent on older backends. */
  entrance_to_major?: EntranceToMajor | null;
};

// Last successful timeline per user, so the Account checklist can render from
// cache on focus instead of blocking on a fetch it shares with Home/Timeline.
const timelineCache = new Map<string, TimelineData>();

export function getCachedTimeline(userId: string): TimelineData | null {
  return timelineCache.get(userId) ?? null;
}

/** Drop the cached timeline. See invalidateAudit — same reasoning, and the
 *  Entrance to Major checklist reads its gate from here, so a stale entry shows
 *  a course as still taken after the student has swapped it away. */
export function invalidateTimeline(userId?: string): void {
  if (userId) timelineCache.delete(userId);
  else timelineCache.clear();
}

export async function getTimeline(userId: string): Promise<TimelineData> {
  const res = await api.get<TimelineData>("/timeline", { headers: { "x-user-id": userId } });
  timelineCache.set(userId, res.data);
  return res.data;
}
