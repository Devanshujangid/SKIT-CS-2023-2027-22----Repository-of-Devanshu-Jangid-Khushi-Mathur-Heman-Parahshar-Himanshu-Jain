import { describe, it, expect } from "vitest";
import {
  computeLearningTrendDeltas,
  computeMonthlySummaryStats,
  normalizeLearningTrends,
  normalizeMonthlyPerformance,
} from "./analyticsRollups";

describe("analyticsRollups", () => {
  it("parses extended monthly_performance and learning_trends arrays from /api/v1/analytics/summary", () => {
    const payload = {
      success: true,
      monthly_performance: [
        { label: "Week 1", planned_hours: 30, actual_hours: 27, completion_rate: 90 },
        { label: "Week 2", planned_hours: 32, actual_hours: 32, completion_rate: 100 },
      ],
      learning_trends: [
        { week: "Wk 1", study_hours: 20, completion_rate: 75, target_hours: 25 },
        { week: "Wk 2", study_hours: 25, completion_rate: 85, target_hours: 25 },
      ],
    };

    const monthly = normalizeMonthlyPerformance(payload);
    expect(monthly).toHaveLength(2);
    expect(monthly[1]).toEqual({
      label: "Week 2",
      plannedHours: 32,
      actualHours: 32,
      completionRate: 100,
    });

    const stats = computeMonthlySummaryStats(monthly);
    expect(stats.totalPlannedHours).toBe(62);
    expect(stats.totalActualHours).toBe(59);
    expect(stats.averageAdherence).toBe(95);

    const trends = normalizeLearningTrends(payload);
    const deltas = computeLearningTrendDeltas(trends);
    expect(deltas.hoursDeltaPercent).toBe(25);
    expect(deltas.consistencyDeltaPoints).toBe(10);
  });

  it("derives safe sparse fallback points when multi-week arrays are absent", () => {
    const sparsePayload = {
      success: true,
      overview: {
        total_scheduled_hours: 12.5,
        total_actual_hours: 10.0,
        adherence_rate: 80,
        total_tasks_count: 6,
        completion_percentage: 83,
      },
    };

    const monthly = normalizeMonthlyPerformance(sparsePayload);
    expect(monthly).toEqual([
      {
        label: "Current Week",
        plannedHours: 12.5,
        actualHours: 10.0,
        completionRate: 80,
      },
    ]);

    const trends = normalizeLearningTrends(sparsePayload);
    expect(trends).toHaveLength(2);
    expect(trends[1].studyHours).toBe(10);
    expect(trends[1].completionRate).toBe(83);
  });

  it("returns empty arrays for brand-new accounts with zero tasks and hours", () => {
    const emptyPayload = {
      success: true,
      overview: {
        total_scheduled_hours: 0,
        total_actual_hours: 0,
        total_tasks_count: 0,
      },
    };

    expect(normalizeMonthlyPerformance(emptyPayload)).toEqual([]);
    expect(normalizeLearningTrends(emptyPayload)).toEqual([]);
  });
});
