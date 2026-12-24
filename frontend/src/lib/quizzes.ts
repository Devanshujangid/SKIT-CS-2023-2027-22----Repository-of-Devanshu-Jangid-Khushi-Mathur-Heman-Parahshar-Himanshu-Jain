export interface QuizQuestion {
  id: string;
  question: string;
  options: string[];
  correct_answer: string;
  correct_option_index: number;
  explanation?: string;
  tested_concept?: string;
  difficulty?: "easy" | "medium" | "hard";
}

export interface QuizData {
  title?: string;
  topic: string;
  subject: string;
  difficulty?: string;
  diagnostic_context?: string;
  estimated_duration_minutes?: number;
  pass_threshold_percentage?: number;
  remedial_study_tip?: string;
  questions: QuizQuestion[];
}

export interface QuizAnswerRecord {
  question_id: string;
  question: string;
  selected_answer: string;
  correct_answer: string;
  is_correct: boolean;
}

export interface QuizAttemptRecord {
  id: string;
  topic: string;
  subject: string;
  score: number;
  total_questions: number;
  percentage: number;
  submitted_at: string;
  answers?: QuizAnswerRecord[];
}

export interface QuizPerformanceStats {
  averageScore: number;
  totalCompleted: number;
  latestAttempt: QuizAttemptRecord | null;
}

export const QUIZ_HISTORY_STORAGE_KEY = "slp_quiz_history";
export const QUIZ_HISTORY_EVENT = "slp_quiz_history_updated";
export const OPEN_AI_ASSISTANT_EVENT = "slp_open_ai_assistant";

export const SAMPLE_WEAK_TOPIC_QUIZ: QuizData = {
  title: "Diagnostic Quiz: Process Synchronization",
  subject: "Operating Systems",
  topic: "Process Synchronization",
  difficulty: "intermediate",
  diagnostic_context:
    "Targeted review generated from your active weak-topic telemetry.",
  estimated_duration_minutes: 5,
  pass_threshold_percentage: 70,
  remedial_study_tip:
    "Review Peterson's Algorithm invariants and atomic wait()/signal() semaphore semantics before your next mock test.",
  questions: [
    {
      id: "q1",
      question:
        "Which three requirements must any valid solution to the critical section problem satisfy?",
      options: [
        "Mutual Exclusion, Progress, and Bounded Waiting",
        "Atomicity, Durability, and Isolation",
        "Preemption, Circular Wait, and Hold & Wait",
        "Deadlock Prevention, Starvation, and Paging",
      ],
      correct_answer: "Mutual Exclusion, Progress, and Bounded Waiting",
      correct_option_index: 0,
      explanation:
        "A correct critical section solution guarantees only one process executes inside it (Mutual Exclusion), non-waiting processes don't block others (Progress), and waiting times have a finite upper bound (Bounded Waiting).",
      tested_concept: "Critical Section Requirements",
      difficulty: "easy",
    },
    {
      id: "q2",
      question:
        "In Peterson's Algorithm for two processes P0 and P1, which shared variable decides whose turn it is to enter if both set their flag to true?",
      options: ["mutex", "turn", "count", "semaphore"],
      correct_answer: "turn",
      correct_option_index: 1,
      explanation:
        "Both processes set flag[i] = true and turn = j. Because turn can only hold one value at a time, whichever process writes turn last yields priority to the other, preventing simultaneous entry.",
      tested_concept: "Peterson's Algorithm",
      difficulty: "medium",
    },
    {
      id: "q3",
      question:
        "What does the atomic wait(S) (P operation) do on a counting semaphore S initialized to a positive integer?",
      options: [
        "Increments S and wakes a blocked process",
        "Resets S to 0 immediately",
        "Decrements S, and blocks if S becomes negative (or waits while S <= 0)",
        "Checks S without modifying its value",
      ],
      correct_answer:
        "Decrements S, and blocks if S becomes negative (or waits while S <= 0)",
      correct_option_index: 2,
      explanation:
        "wait(S) atomically decrements S (or spins/blocks while S <= 0). signal(S) performs the inverse by incrementing S and waking a waiting process.",
      tested_concept: "Semaphore Semantics",
      difficulty: "medium",
    },
    {
      id: "q4",
      question:
        "Which condition is NOT one of Coffman's four necessary conditions for a deadlock to occur?",
      options: [
        "Mutual Exclusion",
        "Hold and Wait",
        "No Preemption",
        "Bounded Waiting",
      ],
      correct_answer: "Bounded Waiting",
      correct_option_index: 3,
      explanation:
        "Coffman's four deadlock conditions are Mutual Exclusion, Hold and Wait, No Preemption, and Circular Wait. Bounded Waiting is a requirement for critical section solutions, not a deadlock condition.",
      tested_concept: "Deadlock Conditions",
      difficulty: "easy",
    },
  ],
};

function normalizeQuestion(raw: unknown, idx: number): QuizQuestion | null {
  if (!raw || typeof raw !== "object") return null;
  const q = raw as Record<string, unknown>;

  const questionText = String(q.question_text ?? q.question ?? "").trim();
  const rawOptions = Array.isArray(q.options) ? q.options : [];
  const options = rawOptions
    .map((opt) => {
      if (typeof opt === "string") return opt.trim();
      if (opt && typeof opt === "object") {
        const o = opt as Record<string, unknown>;
        return String(o.text ?? o.label ?? "").trim();
      }
      return String(opt ?? "").trim();
    })
    .filter(Boolean);

  if (!questionText || options.length < 2) return null;

  let correctIndex = -1;
  let correctAnswer = "";

  if (typeof q.correct_option_index === "number" && Number.isInteger(q.correct_option_index)) {
    correctIndex = q.correct_option_index;
    correctAnswer = options[correctIndex] ?? "";
  } else if (typeof q.correct_answer === "string" && q.correct_answer.trim()) {
    const rawAns = q.correct_answer.trim();
    const exactIdx = options.findIndex(
      (opt) => opt.toLowerCase() === rawAns.toLowerCase()
    );
    if (exactIdx >= 0) {
      correctIndex = exactIdx;
      correctAnswer = options[exactIdx];
    } else if (/^[A-D]$/i.test(rawAns)) {
      const letterIdx = rawAns.toUpperCase().charCodeAt(0) - 65;
      if (letterIdx >= 0 && letterIdx < options.length) {
        correctIndex = letterIdx;
        correctAnswer = options[letterIdx];
      }
    } else {
      correctIndex = 0;
      correctAnswer = rawAns;
    }
  } else if (typeof q.correct_answer === "number" && Number.isInteger(q.correct_answer)) {
    correctIndex = q.correct_answer;
    correctAnswer = options[correctIndex] ?? "";
  }

  if (correctIndex < 0 || correctIndex >= options.length) {
    correctIndex = 0;
    correctAnswer = options[0];
  }

  const difficultyRaw = String(q.difficulty ?? "").toLowerCase();
  const difficulty: QuizQuestion["difficulty"] =
    difficultyRaw === "easy" || difficultyRaw === "medium" || difficultyRaw === "hard"
      ? difficultyRaw
      : undefined;

  return {
    id: String(q.question_id ?? q.id ?? `q-${idx + 1}`),
    question: questionText,
    options,
    correct_answer: correctAnswer,
    correct_option_index: correctIndex,
    explanation: typeof q.explanation === "string" && q.explanation.trim()
      ? q.explanation.trim()
      : undefined,
    tested_concept: typeof q.tested_concept === "string" && q.tested_concept.trim()
      ? q.tested_concept.trim()
      : undefined,
    difficulty,
  };
}

function normalizeQuizObject(raw: unknown): QuizData | null {
  if (!raw || typeof raw !== "object" || Array.isArray(raw)) return null;
  const obj = raw as Record<string, unknown>;

  if (!Array.isArray(obj.questions) || obj.questions.length === 0) return null;

  const questions = obj.questions
    .map((q, idx) => normalizeQuestion(q, idx))
    .filter((q): q is QuizQuestion => q !== null);

  if (questions.length === 0) return null;

  const topic = String(obj.target_topic ?? obj.topic ?? obj.quiz_title ?? "Diagnostic Review").trim();
  const subject = String(obj.target_subject ?? obj.subject ?? "General Study").trim();

  return {
    title: typeof obj.quiz_title === "string" && obj.quiz_title.trim()
      ? obj.quiz_title.trim()
      : typeof obj.title === "string" && obj.title.trim()
        ? obj.title.trim()
        : `Quiz: ${topic}`,
    topic,
    subject,
    difficulty: typeof obj.difficulty === "string" ? obj.difficulty : undefined,
    diagnostic_context:
      typeof obj.diagnostic_context === "string" ? obj.diagnostic_context : undefined,
    estimated_duration_minutes:
      typeof obj.estimated_duration_minutes === "number"
        ? obj.estimated_duration_minutes
        : undefined,
    pass_threshold_percentage:
      typeof obj.pass_threshold_percentage === "number"
        ? obj.pass_threshold_percentage
        : 70,
    remedial_study_tip:
      typeof obj.remedial_study_tip === "string" ? obj.remedial_study_tip : undefined,
    questions,
  };
}

function extractJsonCandidates(text: string): string[] {
  const candidates: string[] = [];
  const trimmed = text.trim();
  if (!trimmed) return candidates;

  // Fenced JSON blocks (```json ... ``` or ``` ... ```)
  const fenceRegex = /```(?:json)?\s*([\s\S]*?)```/gi;
  let match: RegExpExecArray | null;
  while ((match = fenceRegex.exec(trimmed)) !== null) {
    if (match[1]?.trim()) candidates.push(match[1].trim());
  }

  // Entire string if it looks like a JSON object
  if (trimmed.startsWith("{") && trimmed.endsWith("}")) {
    candidates.push(trimmed);
  }

  // Substring from first "{" to last "}" if prose wraps JSON
  const firstBrace = trimmed.indexOf("{");
  const lastBrace = trimmed.lastIndexOf("}");
  if (firstBrace >= 0 && lastBrace > firstBrace) {
    candidates.push(trimmed.slice(firstBrace, lastBrace + 1));
  }

  return candidates;
}

export function extractQuizFromPayload(raw: unknown): QuizData | null {
  if (!raw) return null;

  if (typeof raw === "object" && !Array.isArray(raw)) {
    const obj = raw as Record<string, unknown>;
    const direct = normalizeQuizObject(obj);
    if (direct) return direct;

    if (obj.quiz) {
      const nested = extractQuizFromPayload(obj.quiz);
      if (nested) return nested;
    }

    if (typeof obj.explanation === "string") {
      const fromExplanation = extractQuizFromPayload(obj.explanation);
      if (fromExplanation) return fromExplanation;
    }

    if (typeof obj.message === "string") {
      const fromMessage = extractQuizFromPayload(obj.message);
      if (fromMessage) return fromMessage;
    }

    return null;
  }

  if (typeof raw === "string") {
    for (const candidate of extractJsonCandidates(raw)) {
      try {
        const parsed = JSON.parse(candidate);
        const quiz = normalizeQuizObject(parsed) ?? (parsed?.quiz ? normalizeQuizObject(parsed.quiz) : null);
        if (quiz) return quiz;
      } catch {
        // Continue trying remaining candidates
      }
    }
  }

  return null;
}

export function loadQuizHistory(): QuizAttemptRecord[] {
  if (typeof window === "undefined") return [];
  try {
    const raw = window.localStorage.getItem(QUIZ_HISTORY_STORAGE_KEY);
    if (!raw) return [];
    const parsed = JSON.parse(raw);
    if (!Array.isArray(parsed)) return [];
    return parsed
      .filter((item): item is QuizAttemptRecord => {
        if (!item || typeof item !== "object") return false;
        const r = item as Record<string, unknown>;
        return (
          typeof r.topic === "string" &&
          typeof r.score === "number" &&
          typeof r.total_questions === "number" &&
          typeof r.percentage === "number"
        );
      })
      .sort(
        (a, b) =>
          new Date(b.submitted_at || 0).getTime() -
          new Date(a.submitted_at || 0).getTime()
      );
  } catch {
    return [];
  }
}

export function saveQuizAttempt(record: QuizAttemptRecord): QuizAttemptRecord[] {
  const existing = loadQuizHistory().filter((item) => item.id !== record.id);
  const updated = [record, ...existing].slice(0, 50);

  if (typeof window !== "undefined") {
    try {
      window.localStorage.setItem(QUIZ_HISTORY_STORAGE_KEY, JSON.stringify(updated));
      window.dispatchEvent(new CustomEvent(QUIZ_HISTORY_EVENT));
    } catch (err) {
      console.warn("Could not save quiz history to localStorage:", err);
    }
  }

  return updated;
}

export function normalizeBackendQuizHistory(raw: unknown): QuizAttemptRecord[] {
  if (!raw) return [];
  const list = Array.isArray(raw)
    ? raw
    : typeof raw === "object" && raw !== null
      ? ((raw as Record<string, unknown>).history ??
          (raw as Record<string, unknown>).quizzes ??
          (raw as Record<string, unknown>).attempts ??
          [])
      : [];

  if (!Array.isArray(list)) return [];

  return list
    .filter((item): item is Record<string, unknown> => Boolean(item && typeof item === "object"))
    .map((item, idx) => {
      const score = Number(item.score ?? 0);
      const totalQuestions = Math.max(1, Number(item.total_questions ?? item.total ?? 1));
      const pctRaw = item.percentage ?? item.score_percentage;
      const percentage =
        typeof pctRaw === "number" && Number.isFinite(pctRaw)
          ? Math.round(pctRaw)
          : Math.round((score / totalQuestions) * 100);

      return {
        id: String(item.id ?? `quiz-${idx + 1}`),
        topic: String(item.topic ?? item.quiz_title ?? "General Topic"),
        subject: String(item.subject ?? "General Study"),
        score,
        total_questions: totalQuestions,
        percentage: Math.max(0, Math.min(100, percentage)),
        submitted_at: String(
          item.submitted_at ?? item.created_at ?? new Date().toISOString()
        ),
      };
    })
    .sort(
      (a, b) =>
        new Date(b.submitted_at || 0).getTime() -
        new Date(a.submitted_at || 0).getTime()
    );
}

export function computeQuizStats(history: QuizAttemptRecord[]): QuizPerformanceStats {
  if (!history.length) {
    return {
      averageScore: 0,
      totalCompleted: 0,
      latestAttempt: null,
    };
  }

  const totalPct = history.reduce((acc, item) => acc + item.percentage, 0);
  return {
    averageScore: Math.round(totalPct / history.length),
    totalCompleted: history.length,
    latestAttempt: history[0],
  };
}
