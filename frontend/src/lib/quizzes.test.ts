import { describe, it, expect, beforeEach } from "vitest";
import {
  computeQuizStats,
  extractQuizFromPayload,
  loadQuizHistory,
  saveQuizAttempt,
} from "./quizzes";

describe("quizzes helpers", () => {
  beforeEach(() => {
    window.localStorage.clear();
  });

  it("parses backend QuizOutputSchema JSON wrapped in code fences", () => {
    const raw = `Here is your quiz:
\`\`\`json
{
  "quiz_title": "OS Diagnostic Quiz",
  "target_subject": "Operating Systems",
  "target_topic": "Deadlocks",
  "difficulty": "intermediate",
  "questions": [
    {
      "question_id": "q1",
      "question_text": "Which algorithm checks safe state?",
      "options": ["Banker's Algorithm", "LRU", "FIFO", "Round Robin"],
      "correct_option_index": 0,
      "explanation": "Banker's Algorithm avoids deadlock by checking safe sequences.",
      "tested_concept": "Deadlock Avoidance",
      "difficulty": "medium"
    }
  ]
}
\`\`\``;

    const quiz = extractQuizFromPayload(raw);
    expect(quiz).not.toBeNull();
    expect(quiz?.subject).toBe("Operating Systems");
    expect(quiz?.topic).toBe("Deadlocks");
    expect(quiz?.questions[0].correct_answer).toBe("Banker's Algorithm");
  });

  it("parses simplified quiz JSON format", () => {
    const quiz = extractQuizFromPayload({
      topic: "TCP/IP",
      subject: "Computer Networks",
      questions: [
        {
          question: "Which layer handles routing?",
          options: ["Transport", "Network", "Data Link", "Physical"],
          correct_answer: "Network",
          explanation: "The Network layer handles IP addressing and routing.",
        },
      ],
    });

    expect(quiz?.topic).toBe("TCP/IP");
    expect(quiz?.questions[0].correct_option_index).toBe(1);
    expect(quiz?.questions[0].correct_answer).toBe("Network");
  });

  it("saves attempts to localStorage and computes performance stats", () => {
    saveQuizAttempt({
      id: "a1",
      topic: "Deadlocks",
      subject: "Operating Systems",
      score: 4,
      total_questions: 5,
      percentage: 80,
      submitted_at: "2026-12-24T10:00:00Z",
    });
    saveQuizAttempt({
      id: "a2",
      topic: "Semaphores",
      subject: "Operating Systems",
      score: 5,
      total_questions: 5,
      percentage: 100,
      submitted_at: "2026-12-24T12:00:00Z",
    });

    const history = loadQuizHistory();
    expect(history).toHaveLength(2);
    const stats = computeQuizStats(history);
    expect(stats.totalCompleted).toBe(2);
    expect(stats.averageScore).toBe(90);
    expect(stats.latestAttempt?.topic).toBe("Semaphores");
  });
});
