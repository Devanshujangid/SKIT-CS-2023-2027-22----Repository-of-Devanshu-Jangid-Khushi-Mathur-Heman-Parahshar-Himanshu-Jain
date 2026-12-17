export interface MonthlyPerformancePoint {
  label: string;
  plannedHours: number;
  actualHours: number;
  completionRate: number;
}

export interface LearningTrendPoint {
  week: string;
  studyHours: number;
  completionRate: number;
  targetHours: number;
}

export interface MonthlySummaryStats {
  totalPlannedHours: number;
  totalActualHours: number;
  averageAdherence: number;
}

export interface LearningTrendDeltas {
  hoursDeltaPercent: number | null;
  hoursDeltaAbsolute: number | null;
  consistencyDeltaPoints: number | null;
  latestHours: number;
  latestConsistency: number;
}

export const BENCHMARK_MONTHLY_PERFORMANCE: MonthlyPerformancePoint[] = [
  { label: "Week 1", plannedHours: 32.0, actualHours: 29.0, completionRate: 91 },
  { label: "Week 2", plannedHours: 34.0, actualHours: 31.5, completionRate: 93 },
  { label: "Week 3", plannedHours: 35.0, actualHours: 30.2, completionRate: 86 },
  { label: "Week 4", plannedHours: 34.5, actualHours: 30.8, completionRate: 89 },
];

export const BENCHMARK_LEARNING_TRENDS: LearningTrendPoint[] = [
  { week: "Wk 1", studyHours: 26.0, completionRate: 78, targetHours: 28.0 },
  { week: "Wk 2", studyHours: 29.0, completionRate: 83, targetHours: 30.0 },
  { week: "Wk 3", studyHours: 28.0, completionRate: 80, targetHours: 32.0 },
  { week: "Wk 4", studyHours: 30.0, completionRate: 88, targetHours: 30.0 },
  { week: "Wk 5", studyHours: 32.0, completionRate: 87, targetHours: 34.0 },
  { week: "Wk 6", studyHours: 31.0, completionRate: 84, targetHours: 35.0 },
  { week: "Wk 7", studyHours: 33.0, completionRate: 91, targetHours: 34.0 },
  { week: "Wk 8", studyHours: 30.8, completionRate: 89, targetHours: 34.5 },
];

function toFiniteNumber(value: unknown, fallback = 0): number {
  if (typeof value === "number" && Number.isFinite(value)) return value;
  if (typeof value === "string" && value.trim() !== "") {
    const parsed = Number(value);
    if (Number.isFinite(parsed)) return parsed;
  }
  return fallback;
}

function clampPercentage(value: number): number {
  if (!Number.isFinite(value)) return 0;
  return Math.max(0, Math.min(100, Math.round(value)));
}

export function normalizeMonthlyPerformance(
  summaryJson: Record<string, unknown> | null | undefined
): MonthlyPerformancePoint[] {
  if (!summaryJson || typeof summaryJson !== "object") return [];

  const rawArray =
    summaryJson.monthly_performance ??
    summaryJson.monthly_rollup ??
    summaryJson.monthly_summary ??
    summaryJson.monthly_hours;

  if (Array.isArray(rawArray) && rawArray.length > 0) {
    const mapped = rawArray
      .filter((item): item is Record<string, unknown> => Boolean(item && typeof item === "object"))
      .map((item, idx) => {
        const label = String(
          item.label || item.month || item.week || item.period || `Period ${idx + 1}`
        );
        const planned = Math.max(
          0,
          Number(
            toFiniteNumber(
              item.planned_hours ?? item.scheduled_hours ?? item.planned ?? item.scheduled,
              0
            ).toFixed(1)
          )
        );
        const actual = Math.max(
          0,
          Number(toFiniteNumber(item.actual_hours ?? item.actual ?? item.hours, 0).toFixed(1))
        );
        const rawComp =
          item.completion_rate ??
          item.completion_percentage ??
          item.adherence_rate ??
          item.completion;
        const computedComp =
          rawComp !== undefined && rawComp !== null
            ? toFiniteNumber(rawComp, 0)
            : planned > 0
              ? (actual / planned) * 100
              : 0;

        return {
          label,
          plannedHours: planned,
          actualHours: actual,
          completionRate: clampPercentage(computedComp),
        };
      });

    if (mapped.length > 0) return mapped;
  }

  // Fallback derivation from overview if multi-week rollup isn't returned by backend yet
  const overview = (summaryJson.overview ?? {}) as Record<string, unknown>;
  const totalTasks = toFiniteNumber(overview.total_tasks_count, 0);
  const totalSched = toFiniteNumber(overview.total_scheduled_hours, 0);
  const totalAct = toFiniteNumber(overview.total_actual_hours, 0);
  const adherence = clampPercentage(toFiniteNumber(overview.adherence_rate, 0));
  const completionPct = clampPercentage(toFiniteNumber(overview.completion_percentage, adherence));

  if (totalTasks <= 0 && totalSched <= 0 && totalAct <= 0) {
    return [];
  }

  const basePlanned = Math.max(0, Number(totalSched.toFixed(1)));
  const baseActual = Math.max(0, Number(totalAct.toFixed(1)));
  const currentRate = basePlanned > 0 ? clampPercentage((baseActual / basePlanned) * 100) : completionPct;

  return [
    {
      label: "Current Week",
      plannedHours: basePlanned,
      actualHours: baseActual,
      completionRate: currentRate,
    },
  ];
}

export function computeMonthlySummaryStats(
  points: MonthlyPerformancePoint[]
): MonthlySummaryStats {
  if (points.length === 0) {
    return {
      totalPlannedHours: 0,
      totalActualHours: 0,
      averageAdherence: 0,
    };
  }

  const totalPlannedHours = Number(
    points.reduce((acc, p) => acc + Math.max(0, p.plannedHours), 0).toFixed(1)
  );
  const totalActualHours = Number(
    points.reduce((acc, p) => acc + Math.max(0, p.actualHours), 0).toFixed(1)
  );
  const averageAdherence = Math.round(
    points.reduce((acc, p) => acc + clampPercentage(p.completionRate), 0) / points.length
  );

  return {
    totalPlannedHours,
    totalActualHours,
    averageAdherence,
  };
}

export function normalizeLearningTrends(
  summaryJson: Record<string, unknown> | null | undefined
): LearningTrendPoint[] {
  if (!summaryJson || typeof summaryJson !== "object") return [];

  const rawArray =
    summaryJson.learning_trends ??
    summaryJson.weekly_trends ??
    summaryJson.multi_week_trends ??
    summaryJson.trends;

  if (Array.isArray(rawArray) && rawArray.length > 0) {
    const mapped = rawArray
      .filter((item): item is Record<string, unknown> => Boolean(item && typeof item === "object"))
      .map((item, idx) => {
        const week = String(item.week || item.label || item.period || `Wk ${idx + 1}`);
        const studyHours = Math.max(
          0,
          Number(
            toFiniteNumber(item.study_hours ?? item.actual_hours ?? item.hours ?? item.actual, 0).toFixed(1)
          )
        );
        const targetHours = Math.max(
          0,
          Number(
            toFiniteNumber(
              item.target_hours ?? item.planned_hours ?? item.scheduled_hours ?? item.scheduled,
              studyHours
            ).toFixed(1)
          )
        );
        const rawRate =
          item.completion_rate ??
          item.consistency ??
          item.adherence_rate ??
          item.completion_percentage ??
          item.completion;
        const computedRate =
          rawRate !== undefined && rawRate !== null
            ? toFiniteNumber(rawRate, 0)
            : targetHours > 0
              ? (studyHours / targetHours) * 100
              : 0;

        return {
          week,
          studyHours,
          completionRate: clampPercentage(computedRate),
          targetHours,
        };
      });

    if (mapped.length > 0) return mapped;
  }

  // Fallback derivation when a new student has sparse multi-week data
  const overview = (summaryJson.overview ?? {}) as Record<string, unknown>;
  const totalTasks = toFiniteNumber(overview.total_tasks_count, 0);
  const totalSched = toFiniteNumber(overview.total_scheduled_hours, 0);
  const totalAct = toFiniteNumber(overview.total_actual_hours, 0);
  const completionPct = clampPercentage(
    toFiniteNumber(overview.completion_percentage ?? overview.adherence_rate, 0)
  );

  if (totalTasks <= 0 && totalSched <= 0 && totalAct <= 0) {
    return [];
  }

  return [
    {
      week: "Baseline",
      studyHours: 0,
      completionRate: 0,
      targetHours: Math.max(0, Number(totalSched.toFixed(1))),
    },
    {
      week: "Current Wk",
      studyHours: Math.max(0, Number(totalAct.toFixed(1))),
      completionRate: completionPct,
      targetHours: Math.max(0, Number(totalSched.toFixed(1))),
    },
  ];
}

export function computeLearningTrendDeltas(
  points: LearningTrendPoint[]
): LearningTrendDeltas {
  if (points.length === 0) {
    return {
      hoursDeltaPercent: null,
      hoursDeltaAbsolute: null,
      consistencyDeltaPoints: null,
      latestHours: 0,
      latestConsistency: 0,
    };
  }

  const latest = points[points.length - 1];
  if (points.length < 2) {
    return {
      hoursDeltaPercent: null,
      hoursDeltaAbsolute: null,
      consistencyDeltaPoints: null,
      latestHours: latest.studyHours,
      latestConsistency: latest.completionRate,
    };
  }

  const prev = points[points.length - 2];
  const hoursDeltaAbsolute = Number((latest.studyHours - prev.studyHours).toFixed(1));
  const hoursDeltaPercent =
    prev.studyHours > 0
      ? Number((((latest.studyHours - prev.studyHours) / prev.studyHours) * 100).toFixed(1))
      : null;
  const consistencyDeltaPoints = Number(
    (latest.completionRate - prev.completionRate).toFixed(1)
  );

  return {
    hoursDeltaPercent,
    hoursDeltaAbsolute,
    consistencyDeltaPoints,
    latestHours: latest.studyHours,
    latestConsistency: latest.completionRate,
  };
}
