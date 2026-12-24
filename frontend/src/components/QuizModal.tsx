"use client";

import { useEffect, useState } from "react";
import { useAuth } from "@clerk/nextjs";
import {
  X,
  CheckCircle2,
  XCircle,
  Sparkles,
  ChevronLeft,
  ChevronRight,
  Trophy,
  RotateCcw,
  Loader2,
  BookOpen,
  AlertCircle,
  Lightbulb,
} from "lucide-react";
import { API_BASE_URL } from "@/lib/api";
import {
  QuizAttemptRecord,
  QuizData,
  saveQuizAttempt,
} from "@/lib/quizzes";

interface QuizModalProps {
  isOpen: boolean;
  quiz: QuizData | null;
  onClose: () => void;
  onQuizCompleted?: (attempt: QuizAttemptRecord) => void;
}

const OPTION_LETTERS = ["A", "B", "C", "D", "E", "F"];

export default function QuizModal({
  isOpen,
  quiz,
  onClose,
  onQuizCompleted,
}: QuizModalProps) {
  const { getToken } = useAuth();
  const [currentIndex, setCurrentIndex] = useState(0);
  const [selectedAnswers, setSelectedAnswers] = useState<Record<string, string>>({});
  const [isSubmitted, setIsSubmitted] = useState(false);
  const [isSubmitting, setIsSubmitting] = useState(false);
  const [submitStatusMessage, setSubmitStatusMessage] = useState<string | null>(null);
  const [resultRecord, setResultRecord] = useState<QuizAttemptRecord | null>(null);

  // Reset modal state whenever a new quiz opens
  useEffect(() => {
    if (isOpen && quiz) {
      setCurrentIndex(0);
      setSelectedAnswers({});
      setIsSubmitted(false);
      setIsSubmitting(false);
      setSubmitStatusMessage(null);
      setResultRecord(null);
    }
  }, [isOpen, quiz]);

  // Close on Escape key
  useEffect(() => {
    if (!isOpen) return;
    const handleKeyDown = (e: KeyboardEvent) => {
      if (e.key === "Escape") onClose();
    };
    window.addEventListener("keydown", handleKeyDown);
    return () => window.removeEventListener("keydown", handleKeyDown);
  }, [isOpen, onClose]);

  if (!isOpen || !quiz || quiz.questions.length === 0) return null;

  const totalQuestions = quiz.questions.length;
  const currentQuestion = quiz.questions[currentIndex];
  const answeredCount = quiz.questions.filter((q) => Boolean(selectedAnswers[q.id])).length;
  const allAnswered = answeredCount === totalQuestions;
  const progressPercent = Math.round(((currentIndex + 1) / totalQuestions) * 100);
  const passThreshold = quiz.pass_threshold_percentage ?? 70;

  const handleSelectOption = (questionId: string, option: string) => {
    if (isSubmitted) return;
    setSelectedAnswers((prev) => ({ ...prev, [questionId]: option }));
  };

  const handleSubmitQuiz = async () => {
    if (!allAnswered || isSubmitting) return;
    setIsSubmitting(true);
    setSubmitStatusMessage(null);

    const answerRecords = quiz.questions.map((q) => {
      const selected = selectedAnswers[q.id] || "";
      const isCorrect =
        selected.trim().toLowerCase() === q.correct_answer.trim().toLowerCase();
      return {
        question_id: q.id,
        question: q.question,
        selected_answer: selected,
        correct_answer: q.correct_answer,
        is_correct: isCorrect,
      };
    });

    const score = answerRecords.filter((a) => a.is_correct).length;
    const percentage = Math.round((score / totalQuestions) * 100);

    const attempt: QuizAttemptRecord = {
      id: `quiz-${Date.now()}`,
      topic: quiz.topic,
      subject: quiz.subject,
      score,
      total_questions: totalQuestions,
      percentage,
      submitted_at: new Date().toISOString(),
      answers: answerRecords,
    };

    // Always persist lightweight copy in localStorage as graceful fallback
    saveQuizAttempt(attempt);
    setResultRecord(attempt);
    setIsSubmitted(true);

    // Sync attempt to backend endpoint with active Clerk JWT
    try {
      const token = await getToken().catch(() => null);
      const response = await fetch(`${API_BASE_URL}/api/v1/quizzes/submit`, {
        method: "POST",
        headers: {
          "Content-Type": "application/json",
          ...(token ? { Authorization: `Bearer ${token}` } : {}),
        },
        body: JSON.stringify({
          topic: quiz.topic,
          subject: quiz.subject,
          quiz_title: quiz.title,
          score,
          total_questions: totalQuestions,
          percentage,
          answers: answerRecords,
        }),
      });

      if (response.ok) {
        setSubmitStatusMessage("Result synced to your academic profile.");
      } else {
        setSubmitStatusMessage("Saved locally (backend quiz sync pending).");
      }
    } catch {
      setSubmitStatusMessage("Saved locally (backend quiz sync pending).");
    } finally {
      setIsSubmitting(false);
      onQuizCompleted?.(attempt);
    }
  };

  const handleRetake = () => {
    setCurrentIndex(0);
    setSelectedAnswers({});
    setIsSubmitted(false);
    setResultRecord(null);
    setSubmitStatusMessage(null);
  };

  const passed = (resultRecord?.percentage ?? 0) >= passThreshold;

  return (
    <div
      className="fixed inset-0 z-[60] flex items-center justify-center bg-slate-900/60 backdrop-blur-xs p-3 sm:p-6 print:hidden"
      role="dialog"
      aria-modal="true"
      aria-labelledby="quiz-modal-title"
    >
      <div className="relative flex w-full max-w-2xl max-h-[92vh] flex-col overflow-hidden rounded-2xl bg-white shadow-2xl border border-slate-200 animate-in fade-in zoom-in-95 duration-200">
        {/* Header */}
        <div className="flex items-start justify-between gap-3 bg-linear-to-r from-slate-900 via-indigo-950 to-slate-900 px-5 py-4 text-white shrink-0">
          <div className="min-w-0">
            <div className="flex flex-wrap items-center gap-2 mb-1">
              <span className="inline-flex items-center gap-1 rounded-full bg-indigo-500/30 border border-indigo-400/30 px-2.5 py-0.5 text-[10px] font-bold uppercase tracking-wider text-indigo-100">
                <Sparkles className="h-3 w-3" />
                {quiz.subject}
              </span>
              {quiz.difficulty && (
                <span className="rounded-full bg-white/10 px-2 py-0.5 text-[10px] font-semibold uppercase text-slate-200">
                  {quiz.difficulty.replace("_", " ")}
                </span>
              )}
            </div>
            <h2
              id="quiz-modal-title"
              className="text-base sm:text-lg font-bold leading-snug text-white truncate"
            >
              {quiz.title || `Quiz: ${quiz.topic}`}
            </h2>
            <p className="mt-0.5 text-xs text-slate-300 truncate">
              Topic: {quiz.topic} • {totalQuestions} {totalQuestions === 1 ? "question" : "questions"}
            </p>
          </div>

          <button
            type="button"
            onClick={onClose}
            aria-label="Close quiz modal"
            className="rounded-lg p-1.5 text-slate-300 hover:bg-white/10 hover:text-white transition-colors cursor-pointer shrink-0"
          >
            <X className="h-5 w-5" />
          </button>
        </div>

        {/* Progress Bar (Active Quiz Mode) */}
        {!isSubmitted && (
          <div className="border-b border-slate-100 bg-slate-50 px-5 py-3 shrink-0">
            <div className="flex items-center justify-between text-xs font-semibold text-slate-600 mb-1.5">
              <span>
                Question {currentIndex + 1} of {totalQuestions}
              </span>
              <span className="text-indigo-600">
                {answeredCount}/{totalQuestions} answered
              </span>
            </div>
            <div className="h-2 w-full overflow-hidden rounded-full bg-slate-200">
              <div
                className="h-full rounded-full bg-linear-to-r from-indigo-500 to-violet-600 transition-all duration-300"
                style={{ width: `${progressPercent}%` }}
              />
            </div>

            {/* Step Dots */}
            <div className="mt-2.5 flex flex-wrap items-center gap-1.5">
              {quiz.questions.map((q, idx) => {
                const isCurrent = idx === currentIndex;
                const isAnswered = Boolean(selectedAnswers[q.id]);
                return (
                  <button
                    key={q.id}
                    type="button"
                    onClick={() => setCurrentIndex(idx)}
                    aria-label={`Go to question ${idx + 1}`}
                    className={`h-6 min-w-6 px-1.5 rounded-md text-[11px] font-bold transition-all cursor-pointer border ${
                      isCurrent
                        ? "bg-indigo-600 text-white border-indigo-600 shadow-2xs"
                        : isAnswered
                          ? "bg-indigo-50 text-indigo-700 border-indigo-200"
                          : "bg-white text-slate-500 border-slate-200 hover:bg-slate-100"
                    }`}
                  >
                    {idx + 1}
                  </button>
                );
              })}
            </div>
          </div>
        )}

        {/* Scrollable Body */}
        <div className="flex-1 overflow-y-auto p-5 space-y-5">
          {!isSubmitted ? (
            <div className="space-y-4">
              {currentQuestion.tested_concept && (
                <div className="inline-flex items-center gap-1.5 rounded-lg bg-slate-100 px-2.5 py-1 text-[11px] font-semibold text-slate-600">
                  <BookOpen className="h-3 w-3 text-indigo-600" />
                  <span>{currentQuestion.tested_concept}</span>
                </div>
              )}

              <h3 className="text-sm sm:text-base font-bold text-slate-900 leading-relaxed">
                {currentQuestion.question}
              </h3>

              <div className="space-y-2.5">
                {currentQuestion.options.map((option, optIdx) => {
                  const isSelected = selectedAnswers[currentQuestion.id] === option;
                  const letter = OPTION_LETTERS[optIdx] || String(optIdx + 1);
                  return (
                    <button
                      key={`${currentQuestion.id}-${optIdx}`}
                      type="button"
                      onClick={() => handleSelectOption(currentQuestion.id, option)}
                      className={`w-full text-left flex items-start gap-3 rounded-xl border p-3.5 transition-all cursor-pointer ${
                        isSelected
                          ? "border-indigo-600 bg-indigo-50/80 ring-2 ring-indigo-500/20"
                          : "border-slate-200 bg-white hover:border-indigo-300 hover:bg-slate-50"
                      }`}
                    >
                      <span
                        className={`flex h-6 w-6 shrink-0 items-center justify-center rounded-lg text-xs font-bold ${
                          isSelected
                            ? "bg-indigo-600 text-white"
                            : "bg-slate-100 text-slate-600"
                        }`}
                      >
                        {letter}
                      </span>
                      <span
                        className={`text-xs sm:text-sm leading-relaxed ${
                          isSelected ? "font-semibold text-indigo-950" : "text-slate-700"
                        }`}
                      >
                        {option}
                      </span>
                    </button>
                  );
                })}
              </div>
            </div>
          ) : (
            /* Results & Review Feedback View */
            <div className="space-y-5">
              {/* Score Banner */}
              <div
                className={`rounded-2xl border p-5 flex flex-col sm:flex-row sm:items-center justify-between gap-4 ${
                  passed
                    ? "bg-emerald-50 border-emerald-200 text-emerald-950"
                    : "bg-amber-50 border-amber-200 text-amber-950"
                }`}
              >
                <div className="flex items-start gap-3">
                  <div
                    className={`rounded-xl p-2.5 shrink-0 ${
                      passed
                        ? "bg-emerald-100 text-emerald-700"
                        : "bg-amber-100 text-amber-700"
                    }`}
                  >
                    {passed ? (
                      <Trophy className="h-6 w-6" />
                    ) : (
                      <AlertCircle className="h-6 w-6" />
                    )}
                  </div>
                  <div>
                    <h3 className="text-base sm:text-lg font-extrabold">
                      {passed ? "Great job! Concept Mastered" : "Keep Practicing — Needs Review"}
                    </h3>
                    <p className="text-xs mt-0.5 opacity-85">
                      You scored{" "}
                      <strong>
                        {resultRecord?.score} / {resultRecord?.total_questions}
                      </strong>{" "}
                      ({resultRecord?.percentage}%). Pass threshold: {passThreshold}%.
                    </p>
                    {submitStatusMessage && (
                      <p className="mt-1.5 text-[11px] font-medium opacity-75">
                        {submitStatusMessage}
                      </p>
                    )}
                  </div>
                </div>

                <div className="flex items-center justify-center rounded-2xl bg-white px-4 py-2.5 shadow-xs border border-slate-200/70 shrink-0">
                  <span
                    className={`text-2xl sm:text-3xl font-extrabold ${
                      passed ? "text-emerald-600" : "text-amber-600"
                    }`}
                  >
                    {resultRecord?.percentage}%
                  </span>
                </div>
              </div>

              {quiz.remedial_study_tip && (
                <div className="flex items-start gap-2.5 rounded-xl border border-indigo-200 bg-indigo-50/60 p-3.5 text-xs text-indigo-950">
                  <Lightbulb className="h-4 w-4 text-indigo-600 shrink-0 mt-0.5" />
                  <span>
                    <strong>Study Tip:</strong> {quiz.remedial_study_tip}
                  </span>
                </div>
              )}

              {/* Question-by-Question Review */}
              <div className="space-y-3">
                <h4 className="text-xs font-bold uppercase tracking-wider text-slate-500">
                  Answer Review
                </h4>
                {quiz.questions.map((q, idx) => {
                  const selected = selectedAnswers[q.id] || "";
                  const isCorrect =
                    selected.trim().toLowerCase() === q.correct_answer.trim().toLowerCase();

                  return (
                    <div
                      key={q.id}
                      className={`rounded-xl border p-4 space-y-2 ${
                        isCorrect
                          ? "border-emerald-200 bg-emerald-50/30"
                          : "border-rose-200 bg-rose-50/30"
                      }`}
                    >
                      <div className="flex items-start gap-2">
                        {isCorrect ? (
                          <CheckCircle2 className="h-4 w-4 text-emerald-600 shrink-0 mt-0.5" />
                        ) : (
                          <XCircle className="h-4 w-4 text-rose-600 shrink-0 mt-0.5" />
                        )}
                        <p className="text-xs sm:text-sm font-bold text-slate-900">
                          Q{idx + 1}. {q.question}
                        </p>
                      </div>

                      <div className="pl-6 space-y-1 text-xs">
                        <p className={isCorrect ? "text-emerald-700 font-medium" : "text-rose-700 font-medium"}>
                          Your answer: {selected || "No answer selected"}
                        </p>
                        {!isCorrect && (
                          <p className="text-emerald-700 font-semibold">
                            Correct answer: {q.correct_answer}
                          </p>
                        )}
                        {q.explanation && (
                          <p className="mt-1.5 rounded-lg bg-white/80 border border-slate-200/80 p-2.5 text-slate-600 leading-relaxed">
                            {q.explanation}
                          </p>
                        )}
                      </div>
                    </div>
                  );
                })}
              </div>
            </div>
          )}
        </div>

        {/* Footer Controls */}
        <div className="flex flex-wrap items-center justify-between gap-3 border-t border-slate-200 bg-slate-50 px-5 py-3.5 shrink-0">
          {!isSubmitted ? (
            <>
              <button
                type="button"
                onClick={() => setCurrentIndex((prev) => Math.max(0, prev - 1))}
                disabled={currentIndex === 0}
                className="inline-flex items-center gap-1 rounded-xl border border-slate-200 bg-white px-3.5 py-2 text-xs font-semibold text-slate-700 hover:bg-slate-100 disabled:opacity-40 transition-colors cursor-pointer"
              >
                <ChevronLeft className="h-4 w-4" />
                <span>Previous</span>
              </button>

              <div className="flex items-center gap-2">
                {currentIndex < totalQuestions - 1 ? (
                  <button
                    type="button"
                    onClick={() =>
                      setCurrentIndex((prev) => Math.min(totalQuestions - 1, prev + 1))
                    }
                    className="inline-flex items-center gap-1 rounded-xl bg-indigo-600 px-4 py-2 text-xs font-semibold text-white hover:bg-indigo-700 transition-colors cursor-pointer shadow-xs"
                  >
                    <span>Next</span>
                    <ChevronRight className="h-4 w-4" />
                  </button>
                ) : null}

                <button
                  type="button"
                  onClick={handleSubmitQuiz}
                  disabled={!allAnswered || isSubmitting}
                  className="inline-flex items-center gap-1.5 rounded-xl bg-emerald-600 px-4 py-2 text-xs font-semibold text-white hover:bg-emerald-700 disabled:opacity-50 disabled:cursor-not-allowed transition-colors cursor-pointer shadow-xs"
                >
                  {isSubmitting ? (
                    <>
                      <Loader2 className="h-3.5 w-3.5 animate-spin" />
                      <span>Submitting...</span>
                    </>
                  ) : (
                    <>
                      <CheckCircle2 className="h-3.5 w-3.5" />
                      <span>Submit Quiz</span>
                    </>
                  )}
                </button>
              </div>
            </>
          ) : (
            <>
              <button
                type="button"
                onClick={handleRetake}
                className="inline-flex items-center gap-1.5 rounded-xl border border-slate-200 bg-white px-4 py-2 text-xs font-semibold text-slate-700 hover:bg-slate-100 transition-colors cursor-pointer"
              >
                <RotateCcw className="h-3.5 w-3.5" />
                <span>Retake Quiz</span>
              </button>
              <button
                type="button"
                onClick={onClose}
                className="inline-flex items-center gap-1.5 rounded-xl bg-indigo-600 px-5 py-2 text-xs font-semibold text-white hover:bg-indigo-700 transition-colors cursor-pointer shadow-xs"
              >
                <span>Done</span>
              </button>
            </>
          )}
        </div>
      </div>
    </div>
  );
}
