"use client";

import { useMemo, useState } from "react";
import { TaskExecutionData } from "@/components/TaskExecutionModal";
import {
  ChevronLeft,
  ChevronRight,
  CalendarDays,
  Clock,
  CheckCircle2,
  AlertCircle,
  Square,
  GraduationCap,
} from "lucide-react";

export interface CalendarScheduleTask {
  id: string;
  subject: string;
  topic: string;
  activity: string;
  duration_minutes: number;
  priority: "high" | "medium" | "low";
  completed?: boolean;
  scheduledDate?: string;
  execution?: TaskExecutionData;
}

export interface CalendarScheduleDay {
  dayNumber: number;
  dayName: string;
  dateStr: string;
  tasks: CalendarScheduleTask[];
}

export interface CalendarExamDate {
  subject: string;
  exam_date?: string;
  date?: string;
}

interface StudyCalendarViewProps {
  schedule: CalendarScheduleDay[];
  completedTaskIds: string[];
  taskExecutions: Record<string, TaskExecutionData>;
  examDates?: CalendarExamDate[] | Record<string, string> | null;
  onSelectTask: (task: CalendarScheduleTask) => void;
  initialReferenceDate?: Date;
}

type TaskVisualStatus = "completed" | "partial" | "missed" | "upcoming";

const WEEKDAY_LABELS = ["Sun", "Mon", "Tue", "Wed", "Thu", "Fri", "Sat"];

const MONTH_NAMES = [
  "January",
  "February",
  "March",
  "April",
  "May",
  "June",
  "July",
  "August",
  "September",
  "October",
  "November",
  "December",
];

function pad2(num: number): string {
  return String(num).padStart(2, "0");
}

export function toLocalDateKey(date: Date): string {
  return `${date.getFullYear()}-${pad2(date.getMonth() + 1)}-${pad2(date.getDate())}`;
}

function parseDateKey(dateKey: string): Date {
  const [y, m, d] = dateKey.split("-").map(Number);
  return new Date(y, (m || 1) - 1, d || 1);
}

function normalizeExamDatesMap(
  examDates: StudyCalendarViewProps["examDates"]
): Record<string, { subject: string; dateKey: string }[]> {
  const map: Record<string, { subject: string; dateKey: string }[]> = {};
  if (!examDates) return map;

  const pushEntry = (subjectRaw: unknown, dateRaw: unknown) => {
    const subject = String(subjectRaw || "").trim();
    const rawDate = String(dateRaw || "").trim();
    if (!subject || !rawDate) return;
    const match = rawDate.match(/^(\d{4}-\d{2}-\d{2})/);
    if (!match) return;
    const dateKey = match[1];
    if (!map[dateKey]) map[dateKey] = [];
    map[dateKey].push({ subject, dateKey });
  };

  if (Array.isArray(examDates)) {
    examDates.forEach((entry) => {
      if (entry && typeof entry === "object") {
        pushEntry(entry.subject, entry.exam_date || entry.date);
      }
    });
  } else if (typeof examDates === "object") {
    Object.entries(examDates).forEach(([subject, dateVal]) => {
      pushEntry(subject, dateVal);
    });
  }

  return map;
}

export default function StudyCalendarView({
  schedule,
  completedTaskIds,
  taskExecutions,
  examDates,
  onSelectTask,
  initialReferenceDate,
}: StudyCalendarViewProps) {
  const today = useMemo(() => {
    const base = initialReferenceDate ? new Date(initialReferenceDate) : new Date();
    return new Date(base.getFullYear(), base.getMonth(), base.getDate());
  }, [initialReferenceDate]);

  const todayKey = useMemo(() => toLocalDateKey(today), [today]);

  const [viewYear, setViewYear] = useState<number>(today.getFullYear());
  const [viewMonth, setViewMonth] = useState<number>(today.getMonth());
  const [selectedDateKey, setSelectedDateKey] = useState<string>(todayKey);

  // Map 7-day schedule tasks onto calendar dates (Monday..Sunday of current week, or explicit scheduledDate)
  const tasksByDateKey = useMemo(() => {
    const map: Record<string, CalendarScheduleTask[]> = {};

    // Find Monday of the current week (0=Sun -> offset 6, 1=Mon -> offset 0, ..., 6=Sat -> offset 5)
    const offsetFromMonday = (today.getDay() + 6) % 7;
    const mondayDate = new Date(today);
    mondayDate.setDate(today.getDate() - offsetFromMonday);

    schedule.forEach((dayItem) => {
      const dayOffset = Math.max(0, (dayItem.dayNumber || 1) - 1);
      const fallbackDate = new Date(mondayDate);
      fallbackDate.setDate(mondayDate.getDate() + dayOffset);
      const fallbackKey = toLocalDateKey(fallbackDate);

      (dayItem.tasks || []).forEach((task) => {
        const explicitMatch = task.scheduledDate?.match(/^(\d{4}-\d{2}-\d{2})/);
        const targetKey = explicitMatch ? explicitMatch[1] : fallbackKey;
        if (!map[targetKey]) map[targetKey] = [];
        map[targetKey].push(task);
      });
    });

    return map;
  }, [schedule, today]);

  const examsByDateKey = useMemo(
    () => normalizeExamDatesMap(examDates),
    [examDates]
  );

  const getTaskVisualStatus = (task: CalendarScheduleTask): TaskVisualStatus => {
    const exec = taskExecutions[task.id] || task.execution;
    const isCompleted = completedTaskIds.includes(task.id) || exec?.status === "completed";
    if (isCompleted) return "completed";
    if (exec?.status === "partially_completed") return "partial";
    if (exec?.status === "missed") return "missed";
    return "upcoming";
  };

  // Build calendar cells for current viewMonth & viewYear
  const calendarCells = useMemo(() => {
    const firstOfMonth = new Date(viewYear, viewMonth, 1);
    const startOffset = firstOfMonth.getDay();
    const daysInMonth = new Date(viewYear, viewMonth + 1, 0).getDate();
    const totalCells = Math.ceil((startOffset + daysInMonth) / 7) * 7;

    const cells: Array<{
      date: Date;
      dateKey: string;
      dayNumber: number;
      inCurrentMonth: boolean;
    }> = [];

    for (let i = 0; i < totalCells; i++) {
      const cellDate = new Date(viewYear, viewMonth, 1 - startOffset + i);
      cells.push({
        date: cellDate,
        dateKey: toLocalDateKey(cellDate),
        dayNumber: cellDate.getDate(),
        inCurrentMonth: cellDate.getMonth() === viewMonth,
      });
    }
    return cells;
  }, [viewYear, viewMonth]);

  const handlePrevMonth = () => {
    if (viewMonth === 0) {
      setViewYear((y) => y - 1);
      setViewMonth(11);
    } else {
      setViewMonth((m) => m - 1);
    }
  };

  const handleNextMonth = () => {
    if (viewMonth === 11) {
      setViewYear((y) => y + 1);
      setViewMonth(0);
    } else {
      setViewMonth((m) => m + 1);
    }
  };

  const handleJumpToToday = () => {
    setViewYear(today.getFullYear());
    setViewMonth(today.getMonth());
    setSelectedDateKey(todayKey);
  };

  const selectedDateObj = useMemo(() => parseDateKey(selectedDateKey), [selectedDateKey]);
  const selectedTasks = tasksByDateKey[selectedDateKey] || [];
  const selectedExams = examsByDateKey[selectedDateKey] || [];

  const formattedSelectedDate = useMemo(
    () =>
      selectedDateObj.toLocaleDateString("en-US", {
        weekday: "long",
        month: "long",
        day: "numeric",
        year: "numeric",
      }),
    [selectedDateObj]
  );

  return (
    <div className="grid grid-cols-1 lg:grid-cols-12 gap-6">
      {/* Monthly Calendar Grid Panel */}
      <div className="lg:col-span-7 rounded-2xl bg-white p-4 sm:p-6 shadow-sm border border-slate-100 min-w-0">
        {/* Calendar Header Controls */}
        <div className="flex flex-wrap items-center justify-between gap-3 pb-4 border-b border-slate-100">
          <div className="flex items-center gap-2">
            <CalendarDays className="h-5 w-5 text-indigo-600 shrink-0" />
            <h3 className="text-base sm:text-lg font-bold text-slate-900">
              {MONTH_NAMES[viewMonth]} {viewYear}
            </h3>
          </div>

          <div className="flex items-center gap-1.5 print:hidden">
            <button
              type="button"
              onClick={handlePrevMonth}
              aria-label="Previous month"
              className="inline-flex h-8 w-8 items-center justify-center rounded-lg border border-slate-200 bg-white text-slate-600 hover:bg-slate-50 hover:text-slate-900 transition-colors cursor-pointer"
            >
              <ChevronLeft className="h-4 w-4" />
            </button>
            <button
              type="button"
              onClick={handleJumpToToday}
              className="inline-flex h-8 items-center justify-center rounded-lg border border-indigo-200 bg-indigo-50 px-3 text-xs font-semibold text-indigo-700 hover:bg-indigo-100 transition-colors cursor-pointer"
            >
              Today
            </button>
            <button
              type="button"
              onClick={handleNextMonth}
              aria-label="Next month"
              className="inline-flex h-8 w-8 items-center justify-center rounded-lg border border-slate-200 bg-white text-slate-600 hover:bg-slate-50 hover:text-slate-900 transition-colors cursor-pointer"
            >
              <ChevronRight className="h-4 w-4" />
            </button>
          </div>
        </div>

        {/* Weekday Headers */}
        <div className="mt-4 grid grid-cols-7 gap-1 sm:gap-1.5 text-center">
          {WEEKDAY_LABELS.map((dayLabel) => (
            <div
              key={dayLabel}
              className="py-1.5 text-[11px] font-bold uppercase tracking-wider text-slate-400"
            >
              {dayLabel}
            </div>
          ))}
        </div>

        {/* 7-Column Calendar Cells */}
        <div className="mt-1 grid grid-cols-7 gap-1 sm:gap-1.5" role="grid" aria-label="Monthly study calendar">
          {calendarCells.map((cell) => {
            const cellTasks = tasksByDateKey[cell.dateKey] || [];
            const cellExams = examsByDateKey[cell.dateKey] || [];
            const isToday = cell.dateKey === todayKey;
            const isSelected = cell.dateKey === selectedDateKey;

            return (
              <button
                key={cell.dateKey}
                type="button"
                onClick={() => {
                  setSelectedDateKey(cell.dateKey);
                  if (!cell.inCurrentMonth) {
                    setViewYear(cell.date.getFullYear());
                    setViewMonth(cell.date.getMonth());
                  }
                }}
                aria-label={`${cell.dateKey}${cellTasks.length > 0 ? `, ${cellTasks.length} study tasks` : ""}${cellExams.length > 0 ? `, ${cellExams.length} exam` : ""}`}
                aria-pressed={isSelected}
                className={`min-w-0 min-h-[54px] sm:min-h-[78px] rounded-xl p-1 sm:p-2 border text-left flex flex-col justify-between transition-all cursor-pointer overflow-hidden ${
                  isSelected
                    ? "border-indigo-600 bg-indigo-50/70 ring-2 ring-indigo-500/20"
                    : isToday
                      ? "border-indigo-300 bg-indigo-50/30 hover:border-indigo-400"
                      : cell.inCurrentMonth
                        ? "border-slate-200/80 bg-white hover:border-slate-300 hover:bg-slate-50/60"
                        : "border-slate-100 bg-slate-50/60 text-slate-400 hover:bg-slate-100/60"
                }`}
              >
                <div className="flex items-center justify-between gap-1 w-full">
                  <span
                    className={`inline-flex h-5 w-5 sm:h-6 sm:w-6 items-center justify-center rounded-full text-[11px] sm:text-xs font-bold ${
                      isToday
                        ? "bg-indigo-600 text-white"
                        : isSelected
                          ? "text-indigo-700"
                          : cell.inCurrentMonth
                            ? "text-slate-700"
                            : "text-slate-400"
                    }`}
                  >
                    {cell.dayNumber}
                  </span>

                  {cellExams.length > 0 && (
                    <span
                      title={`Exam: ${cellExams.map((e) => e.subject).join(", ")}`}
                      className="inline-flex items-center gap-0.5 rounded bg-purple-100 text-purple-700 border border-purple-200 px-1 py-0.5 text-[9px] font-bold"
                    >
                      <GraduationCap className="h-2.5 w-2.5 shrink-0" />
                      <span className="hidden sm:inline">Exam</span>
                    </span>
                  )}
                </div>

                {/* Status Dots & Task Count */}
                {cellTasks.length > 0 && (
                  <div className="mt-1 space-y-1 w-full">
                    <div className="flex flex-wrap items-center gap-1">
                      {cellTasks.slice(0, 4).map((t) => {
                        const st = getTaskVisualStatus(t);
                        const dotColor =
                          st === "completed"
                            ? "bg-emerald-500"
                            : st === "partial"
                              ? "bg-amber-500"
                              : st === "missed"
                                ? "bg-rose-500"
                                : "bg-indigo-500";
                        return (
                          <span
                            key={t.id}
                            className={`h-1.5 w-1.5 sm:h-2 sm:w-2 rounded-full ${dotColor}`}
                          />
                        );
                      })}
                    </div>
                    <span className="hidden sm:block text-[10px] font-semibold text-slate-500 truncate">
                      {cellTasks.length} {cellTasks.length === 1 ? "task" : "tasks"}
                    </span>
                  </div>
                )}
              </button>
            );
          })}
        </div>

        {/* Status Legend */}
        <div className="mt-4 pt-3 border-t border-slate-100 flex flex-wrap items-center gap-x-4 gap-y-2 text-[11px] font-medium text-slate-600">
          <span className="inline-flex items-center gap-1.5">
            <span className="h-2 w-2 rounded-full bg-emerald-500" />
            Completed
          </span>
          <span className="inline-flex items-center gap-1.5">
            <span className="h-2 w-2 rounded-full bg-amber-500" />
            Partial
          </span>
          <span className="inline-flex items-center gap-1.5">
            <span className="h-2 w-2 rounded-full bg-rose-500" />
            Missed
          </span>
          <span className="inline-flex items-center gap-1.5">
            <span className="h-2 w-2 rounded-full bg-indigo-500" />
            Upcoming
          </span>
          <span className="inline-flex items-center gap-1.5">
            <GraduationCap className="h-3.5 w-3.5 text-purple-600" />
            Exam Date
          </span>
        </div>
      </div>

      {/* Selected Day Detail Panel */}
      <div className="lg:col-span-5 rounded-2xl bg-white p-5 sm:p-6 shadow-sm border border-slate-100 flex flex-col justify-between min-w-0">
        <div>
          <div className="flex items-start justify-between gap-2 pb-4 border-b border-slate-100">
            <div>
              <span className="text-[11px] font-bold uppercase tracking-wider text-indigo-600">
                {selectedDateKey === todayKey ? "Today's Focus" : "Selected Date"}
              </span>
              <h3 className="mt-0.5 text-base sm:text-lg font-bold text-slate-900">
                {formattedSelectedDate}
              </h3>
            </div>
            <span className="rounded-full bg-slate-100 px-2.5 py-1 text-xs font-semibold text-slate-600 shrink-0">
              {selectedTasks.length} {selectedTasks.length === 1 ? "session" : "sessions"}
            </span>
          </div>

          {/* Exam Alerts on Selected Date */}
          {selectedExams.length > 0 && (
            <div className="mt-4 space-y-2">
              {selectedExams.map((exam, idx) => (
                <div
                  key={`${exam.subject}-${idx}`}
                  className="flex items-center gap-2.5 rounded-xl border border-purple-200 bg-purple-50 px-3.5 py-2.5 text-xs font-semibold text-purple-900"
                >
                  <GraduationCap className="h-4 w-4 text-purple-600 shrink-0" />
                  <span>
                    Upcoming Exam: <strong>{exam.subject}</strong>
                  </span>
                </div>
              ))}
            </div>
          )}

          {/* Day Tasks List */}
          <div className="mt-4 space-y-3">
            {selectedTasks.length === 0 ? (
              <div className="rounded-2xl border border-dashed border-slate-200 bg-slate-50/70 p-8 text-center">
                <CalendarDays className="mx-auto h-7 w-7 text-slate-300 mb-2" />
                <p className="text-sm font-semibold text-slate-700">
                  No study sessions scheduled
                </p>
                <p className="mt-1 text-xs text-slate-500">
                  Select a highlighted date in the active week to inspect or log study sessions.
                </p>
              </div>
            ) : (
              selectedTasks.map((task) => {
                const status = getTaskVisualStatus(task);
                const exec = taskExecutions[task.id] || task.execution;
                const actualMins =
                  exec?.actual_minutes ?? (status === "completed" ? task.duration_minutes : 0);

                return (
                  <button
                    key={task.id}
                    type="button"
                    onClick={() => onSelectTask(task)}
                    className={`w-full text-left rounded-xl p-3.5 border transition-all cursor-pointer ${
                      status === "completed"
                        ? "bg-emerald-50/50 border-emerald-200 hover:border-emerald-300"
                        : status === "partial"
                          ? "bg-amber-50/50 border-amber-200 hover:border-amber-300"
                          : status === "missed"
                            ? "bg-rose-50/50 border-rose-200 hover:border-rose-300"
                            : "bg-white border-slate-200 hover:border-indigo-300 hover:shadow-xs"
                    }`}
                  >
                    <div className="flex items-start justify-between gap-2">
                      <div className="flex items-start gap-2.5 min-w-0">
                        {status === "completed" ? (
                          <CheckCircle2 className="h-4 w-4 text-emerald-600 mt-0.5 shrink-0" />
                        ) : status === "partial" ? (
                          <Clock className="h-4 w-4 text-amber-600 mt-0.5 shrink-0" />
                        ) : status === "missed" ? (
                          <AlertCircle className="h-4 w-4 text-rose-600 mt-0.5 shrink-0" />
                        ) : (
                          <Square className="h-4 w-4 text-indigo-400 mt-0.5 shrink-0" />
                        )}

                        <div className="min-w-0">
                          <span className="inline-block text-[10px] font-bold uppercase tracking-wider px-2 py-0.5 rounded bg-indigo-50 text-indigo-700">
                            {task.subject}
                          </span>
                          <p
                            className={`mt-1 text-sm font-semibold ${
                              status === "completed"
                                ? "text-slate-500 line-through"
                                : "text-slate-900"
                            }`}
                          >
                            {task.topic}
                          </p>
                          <p className="mt-0.5 text-xs text-slate-500">
                            {task.activity} • {task.duration_minutes} mins
                            {status === "partial" ? ` (${actualMins}m logged)` : ""}
                          </p>
                        </div>
                      </div>

                      <span className="shrink-0 rounded-lg bg-indigo-50 px-2 py-1 text-[11px] font-semibold text-indigo-600">
                        Log
                      </span>
                    </div>
                  </button>
                );
              })
            )}
          </div>
        </div>

        <p className="mt-4 pt-3 border-t border-slate-100 text-[11px] text-slate-400">
          Click any scheduled session to log actual study minutes or update its completion status.
        </p>
      </div>
    </div>
  );
}
