import { describe, it, expect, vi } from "vitest";
import { render, screen, fireEvent } from "@testing-library/react";
import React from "react";
import StudyCalendarView, { CalendarScheduleDay } from "./StudyCalendarView";

describe("StudyCalendarView", () => {
  const referenceDate = new Date(2026, 11, 17); // Thursday, Dec 17, 2026

  const sampleSchedule: CalendarScheduleDay[] = [
    {
      dayNumber: 1, // Monday Dec 14, 2026
      dayName: "Monday",
      dateStr: "Day 1",
      tasks: [
        {
          id: "t-mon-1",
          subject: "Operating Systems",
          topic: "Process Scheduling",
          activity: "Core Concept Study",
          duration_minutes: 90,
          priority: "high",
        },
      ],
    },
    {
      dayNumber: 4, // Thursday Dec 17, 2026
      dayName: "Thursday",
      dateStr: "Day 4",
      tasks: [
        {
          id: "t-thu-1",
          subject: "Computer Networks",
          topic: "TCP Congestion Control",
          activity: "Practice Problems",
          duration_minutes: 60,
          priority: "medium",
        },
      ],
    },
  ];

  it("renders current month, navigates months, highlights exam dates, and opens task execution callback", () => {
    const onSelectTask = vi.fn();

    render(
      <StudyCalendarView
        schedule={sampleSchedule}
        completedTaskIds={["t-mon-1"]}
        taskExecutions={{
          "t-thu-1": { status: "partially_completed", actual_minutes: 30 },
        }}
        examDates={[{ subject: "Operating Systems", exam_date: "2026-12-21" }]}
        onSelectTask={onSelectTask}
        initialReferenceDate={referenceDate}
      />
    );

    expect(screen.getByText("December 2026")).toBeInTheDocument();
    // Today (Thursday Dec 17) should be selected initially and show its task
    expect(screen.getByText("TCP Congestion Control")).toBeInTheDocument();

    // Click task in detail panel -> triggers TaskExecutionModal callback
    fireEvent.click(screen.getByText("TCP Congestion Control"));
    expect(onSelectTask).toHaveBeenCalledTimes(1);
    expect(onSelectTask).toHaveBeenCalledWith(
      expect.objectContaining({ id: "t-thu-1" })
    );

    // Select Monday Dec 14 -> displays completed Monday task
    fireEvent.click(screen.getByLabelText(/2026-12-14/));
    expect(screen.getByText("Process Scheduling")).toBeInTheDocument();

    // Select Dec 21 -> displays Exam alert
    fireEvent.click(screen.getByLabelText(/2026-12-21/));
    expect(screen.getByText(/Upcoming Exam:/i)).toBeInTheDocument();
    expect(screen.getByText("Operating Systems")).toBeInTheDocument();

    // Navigate Next -> January 2027, Previous -> December 2026, Today -> selects Dec 17
    fireEvent.click(screen.getByLabelText("Next month"));
    expect(screen.getByText("January 2027")).toBeInTheDocument();

    fireEvent.click(screen.getByRole("button", { name: "Today" }));
    expect(screen.getByText("December 2026")).toBeInTheDocument();
    expect(screen.getByText("TCP Congestion Control")).toBeInTheDocument();
  });
});
