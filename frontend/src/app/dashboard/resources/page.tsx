"use client";

import { useState, useEffect, useCallback, useMemo, FormEvent } from "react";
import { useAuth } from "@clerk/nextjs";
import DashboardNav from "@/components/DashboardNav";
import { API_BASE_URL } from "@/lib/api";
import {
  DEFAULT_RESOURCES,
  DifficultyLevel,
  LearningResource,
  ResourceProgressMap,
  ResourceProgressStatus,
  getResourceProgressStats,
  getResourceProgressStatus,
  loadResourceProgress,
  normalizeResource,
  saveResourceProgress,
  syncResourceProgressToBackend,
  updateProgressMap,
} from "@/lib/resources";
import {
  Search,
  ExternalLink,
  BookOpen,
  Star,
  CheckCircle2,
  Clock,
  Circle,
  AlertCircle,
  RefreshCw,
  Sparkles,
  RotateCcw,
  X,
  GraduationCap,
} from "lucide-react";

type DifficultyFilter = "All" | DifficultyLevel;

const DIFFICULTY_FILTERS: DifficultyFilter[] = [
  "All",
  "Beginner",
  "Intermediate",
  "Advanced",
];

const QUICK_TOPICS = [
  "Operating Systems",
  "Data Structures",
  "Computer Networks",
  "Database Management",
  "Machine Learning",
  "Cloud Computing",
];

const DIFFICULTY_BADGE_STYLES: Record<DifficultyLevel, string> = {
  Beginner: "bg-emerald-50 text-emerald-700 border-emerald-200",
  Intermediate: "bg-blue-50 text-blue-700 border-blue-200",
  Advanced: "bg-purple-50 text-purple-700 border-purple-200",
};

const PROGRESS_BADGE_CONFIG: Record<
  ResourceProgressStatus,
  { label: string; className: string }
> = {
  not_started: {
    label: "Not Started",
    className: "bg-slate-100 text-slate-600 border-slate-200",
  },
  started: {
    label: "Started",
    className: "bg-amber-50 text-amber-700 border-amber-200",
  },
  completed: {
    label: "Completed",
    className: "bg-emerald-50 text-emerald-700 border-emerald-200",
  },
};

export default function ResourcesPage() {
  const { getToken, isLoaded: isAuthLoaded } = useAuth();

  const [resources, setResources] = useState<LearningResource[]>(DEFAULT_RESOURCES);
  const [searchInput, setSearchInput] = useState<string>("");
  const [activeQuery, setActiveQuery] = useState<string>("");
  const [selectedDifficulty, setSelectedDifficulty] = useState<DifficultyFilter>("All");
  const [progressMap, setProgressMap] = useState<ResourceProgressMap>({});

  const [isLoading, setIsLoading] = useState<boolean>(true);
  const [error, setError] = useState<string | null>(null);
  const [hasSearched, setHasSearched] = useState<boolean>(false);
  const [isFallbackMode, setIsFallbackMode] = useState<boolean>(false);
  const [syncNotice, setSyncNotice] = useState<string | null>(null);

  // Hydrate saved resource progress from localStorage on mount
  useEffect(() => {
    setProgressMap(loadResourceProgress());
  }, []);

  const getDefaultQuery = useCallback((): string => {
    if (typeof window === "undefined") {
      return "Operating Systems Data Structures Computer Networks";
    }
    try {
      const savedProfile = window.localStorage.getItem("slp_user_profile");
      if (savedProfile) {
        const parsed = JSON.parse(savedProfile);
        if (Array.isArray(parsed?.subjects) && parsed.subjects.length > 0) {
          return parsed.subjects.join(" ").trim();
        }
      }
    } catch {
      // Ignore invalid localStorage profile JSON
    }
    return "Operating Systems Data Structures Computer Networks";
  }, []);

  const executeSearch = useCallback(
    async (queryToRun: string, isInitialLoad = false) => {
      const trimmed = queryToRun.trim();
      setIsLoading(true);
      setError(null);
      setIsFallbackMode(false);

      if (!trimmed && !isInitialLoad) {
        setHasSearched(false);
        setActiveQuery("");
        setResources(DEFAULT_RESOURCES);
        setIsLoading(false);
        return;
      }

      const targetQuery = trimmed || getDefaultQuery();

      try {
        const token = await getToken().catch(() => null);

        if (!token) {
          if (isInitialLoad) {
            setResources(DEFAULT_RESOURCES);
            setIsFallbackMode(true);
            return;
          }
          throw new Error("Authentication token unavailable. Please sign in and retry.");
        }

        const response = await fetch(
          `${API_BASE_URL}/api/v1/resources/search?query=${encodeURIComponent(targetQuery)}`,
          {
            method: "GET",
            headers: {
              "Content-Type": "application/json",
              Authorization: `Bearer ${token}`,
            },
          }
        );

        if (!response.ok) {
          let detail = `Resource search failed (status ${response.status})`;
          try {
            const errJson = await response.json();
            if (errJson?.detail) detail = String(errJson.detail);
          } catch {
            // Keep HTTP status message
          }
          throw new Error(detail);
        }

        const data = await response.json();
        const rawList = Array.isArray(data)
          ? data
          : Array.isArray(data?.resources)
            ? data.resources
            : Array.isArray(data?.recommendations)
              ? data.recommendations
              : [];

        const normalized = rawList.map((item: Record<string, unknown>, idx: number) =>
          normalizeResource(item, idx)
        );

        if (isInitialLoad && normalized.length === 0) {
          setResources(DEFAULT_RESOURCES);
          setIsFallbackMode(true);
        } else {
          setResources(normalized);
        }
      } catch (err: unknown) {
        const message =
          err instanceof Error
            ? err.message
            : "Unable to load resources right now. Please try again.";

        if (isInitialLoad) {
          // Ensure initial load is never blank even if backend API is offline
          setResources(DEFAULT_RESOURCES);
          setIsFallbackMode(true);
        } else {
          setError(message);
        }
      } finally {
        setIsLoading(false);
      }
    },
    [getDefaultQuery, getToken]
  );

  // Load recommended/default resources on mount once auth state is ready
  useEffect(() => {
    if (!isAuthLoaded) return;
    executeSearch("", true);
  }, [isAuthLoaded, executeSearch]);

  const handleSearchSubmit = (e: FormEvent<HTMLFormElement>) => {
    e.preventDefault();
    const trimmed = searchInput.trim();
    setActiveQuery(trimmed);
    setHasSearched(Boolean(trimmed));
    executeSearch(trimmed, !trimmed);
  };

  const handleTopicChipClick = (topic: string) => {
    setSearchInput(topic);
    setActiveQuery(topic);
    setHasSearched(true);
    executeSearch(topic, false);
  };

  const handleResetSearchAndFilters = () => {
    setSearchInput("");
    setActiveQuery("");
    setSelectedDifficulty("All");
    setHasSearched(false);
    setError(null);
    executeSearch("", true);
  };

  const handleLoadCuratedFallback = () => {
    setError(null);
    setIsFallbackMode(true);
    if (activeQuery) {
      const qLower = activeQuery.toLowerCase();
      const matched = DEFAULT_RESOURCES.filter(
        (r) =>
          r.title.toLowerCase().includes(qLower) ||
          r.category.toLowerCase().includes(qLower) ||
          r.provider.toLowerCase().includes(qLower) ||
          (r.description && r.description.toLowerCase().includes(qLower))
      );
      setResources(matched);
    } else {
      setResources(DEFAULT_RESOURCES);
    }
  };

  const handleSetProgress = async (
    resource: LearningResource,
    nextStatus: ResourceProgressStatus
  ) => {
    const currentStatus = getResourceProgressStatus(progressMap, resource);
    const resolvedStatus: ResourceProgressStatus =
      currentStatus === nextStatus && nextStatus !== "not_started"
        ? "not_started"
        : nextStatus;

    // 1. Optimistic UI update + localStorage fallback persistence
    const updatedMap = updateProgressMap(progressMap, resource, resolvedStatus);
    setProgressMap(updatedMap);
    saveResourceProgress(updatedMap);

    // 2. Sync to backend progress endpoint with Clerk JWT
    try {
      const token = await getToken().catch(() => null);
      const synced = await syncResourceProgressToBackend(resource, resolvedStatus, token);
      if (!synced) {
        setSyncNotice("Saved locally (will sync when backend progress endpoint is active).");
      } else {
        setSyncNotice(null);
      }
    } catch {
      setSyncNotice("Saved locally (will sync when backend progress endpoint is active).");
    }
  };

  const difficultyCounts = useMemo(() => {
    const counts: Record<DifficultyFilter, number> = {
      All: resources.length,
      Beginner: 0,
      Intermediate: 0,
      Advanced: 0,
    };
    for (const r of resources) {
      counts[r.difficulty] += 1;
    }
    return counts;
  }, [resources]);

  const filteredResources = useMemo(() => {
    if (selectedDifficulty === "All") return resources;
    return resources.filter((r) => r.difficulty === selectedDifficulty);
  }, [resources, selectedDifficulty]);

  const progressStats = useMemo(
    () => getResourceProgressStats(progressMap),
    [progressMap]
  );

  return (
    <main className="min-h-screen bg-slate-50 p-6 sm:p-8">
      <div className="mx-auto max-w-6xl space-y-6">
        <DashboardNav showBackToDashboard />

        {/* Page Header + Progress Summary */}
        <section className="rounded-2xl bg-white p-6 shadow-sm border border-slate-100">
          <div className="flex flex-col gap-4 lg:flex-row lg:items-center lg:justify-between">
            <div>
              <div className="inline-flex items-center gap-2 rounded-full bg-indigo-50 px-3 py-1 text-xs font-semibold text-indigo-700 border border-indigo-100 mb-2">
                <GraduationCap className="h-3.5 w-3.5" />
                <span>Curated Learning Catalog</span>
              </div>
              <h1 className="text-2xl sm:text-3xl font-bold text-slate-900">
                Resource Discovery
              </h1>
              <p className="mt-1 text-sm text-slate-600">
                Search top courses by topic, filter by difficulty, and track what you have started or completed.
              </p>
            </div>

            {/* Compact Progress Tracker */}
            <div className="flex flex-wrap items-center gap-3 rounded-xl border border-slate-200 bg-slate-50/80 px-4 py-3">
              <div className="flex items-center gap-2 text-xs font-semibold text-emerald-700 bg-emerald-50 border border-emerald-200 px-2.5 py-1 rounded-lg">
                <CheckCircle2 className="h-3.5 w-3.5 text-emerald-600" />
                <span>{progressStats.completedCount} Completed</span>
              </div>
              <div className="flex items-center gap-2 text-xs font-semibold text-amber-700 bg-amber-50 border border-amber-200 px-2.5 py-1 rounded-lg">
                <Clock className="h-3.5 w-3.5 text-amber-600" />
                <span>{progressStats.startedCount} Started</span>
              </div>
              <span className="text-xs text-slate-500 font-medium">
                {progressStats.trackedCount} tracked total
              </span>
            </div>
          </div>

          {/* Search Bar */}
          <form onSubmit={handleSearchSubmit} className="mt-6">
            <div className="flex flex-col sm:flex-row gap-3">
              <div className="relative flex-1">
                <Search className="pointer-events-none absolute left-3.5 top-1/2 h-4 w-4 -translate-y-1/2 text-slate-400" />
                <input
                  type="text"
                  value={searchInput}
                  onChange={(e) => setSearchInput(e.target.value)}
                  placeholder="Search topics, subjects, or skills (e.g., Operating Systems, Algorithms, SQL)..."
                  aria-label="Search learning resources by topic"
                  className="w-full rounded-xl border border-slate-200 bg-slate-50/60 py-3 pl-10 pr-10 text-sm text-slate-900 placeholder:text-slate-400 focus:border-indigo-500 focus:bg-white focus:outline-none focus:ring-2 focus:ring-indigo-500/20 transition-all"
                />
                {searchInput && (
                  <button
                    type="button"
                    onClick={() => setSearchInput("")}
                    aria-label="Clear search input"
                    className="absolute right-3 top-1/2 -translate-y-1/2 rounded-md p-1 text-slate-400 hover:bg-slate-200/70 hover:text-slate-600 transition-colors cursor-pointer"
                  >
                    <X className="h-4 w-4" />
                  </button>
                )}
              </div>

              <button
                type="submit"
                disabled={isLoading}
                className="inline-flex items-center justify-center gap-2 rounded-xl bg-indigo-600 px-5 py-3 text-sm font-semibold text-white shadow-sm hover:bg-indigo-700 active:scale-99 transition-all disabled:opacity-60 cursor-pointer shrink-0"
              >
                <Search className="h-4 w-4" />
                <span>Search Resources</span>
              </button>
            </div>
          </form>

          {/* Quick Topic Chips + Difficulty Filter Pills */}
          <div className="mt-4 flex flex-col gap-4 border-t border-slate-100 pt-4 sm:flex-row sm:items-center sm:justify-between">
            <div className="flex flex-wrap items-center gap-1.5">
              <span className="text-xs font-semibold text-slate-400 mr-1">Topics:</span>
              {QUICK_TOPICS.map((topic) => {
                const isActiveTopic = activeQuery.toLowerCase() === topic.toLowerCase();
                return (
                  <button
                    key={topic}
                    type="button"
                    onClick={() => handleTopicChipClick(topic)}
                    className={`rounded-lg px-2.5 py-1 text-xs font-medium transition-colors cursor-pointer border ${
                      isActiveTopic
                        ? "bg-indigo-50 text-indigo-700 border-indigo-200 font-semibold"
                        : "bg-white text-slate-600 border-slate-200 hover:bg-slate-100 hover:text-slate-900"
                    }`}
                  >
                    {topic}
                  </button>
                );
              })}
            </div>

            {/* Difficulty Filter Pills */}
            <div className="flex flex-wrap items-center gap-2" role="group" aria-label="Filter by difficulty">
              {DIFFICULTY_FILTERS.map((level) => {
                const isSelected = selectedDifficulty === level;
                return (
                  <button
                    key={level}
                    type="button"
                    onClick={() => setSelectedDifficulty(level)}
                    className={`inline-flex items-center gap-1.5 rounded-full px-3.5 py-1.5 text-xs font-semibold transition-all cursor-pointer border ${
                      isSelected
                        ? "bg-indigo-600 text-white border-indigo-600 shadow-xs"
                        : "bg-white text-slate-600 border-slate-200 hover:bg-slate-100 hover:text-slate-900"
                    }`}
                  >
                    <span>{level}</span>
                    <span
                      className={`rounded-full px-1.5 py-0.2 text-[10px] font-bold ${
                        isSelected
                          ? "bg-indigo-700 text-indigo-100"
                          : "bg-slate-100 text-slate-500"
                      }`}
                    >
                      {difficultyCounts[level]}
                    </span>
                  </button>
                );
              })}
            </div>
          </div>
        </section>

        {/* Status / Context Bar */}
        {(hasSearched || isFallbackMode || syncNotice) && !error && (
          <div className="flex flex-wrap items-center justify-between gap-2 rounded-xl border border-slate-200 bg-white px-4 py-2.5 text-xs text-slate-600 shadow-2xs">
            <div className="flex flex-wrap items-center gap-2">
              {hasSearched && activeQuery ? (
                <span className="inline-flex items-center gap-1.5 font-medium">
                  <Sparkles className="h-3.5 w-3.5 text-indigo-600" />
                  Showing results for <strong className="text-slate-900">&ldquo;{activeQuery}&rdquo;</strong>
                  {selectedDifficulty !== "All" && (
                    <span>in <strong>{selectedDifficulty}</strong></span>
                  )}
                </span>
              ) : (
                <span className="inline-flex items-center gap-1.5 font-medium">
                  <BookOpen className="h-3.5 w-3.5 text-indigo-600" />
                  Showing curated recommended resources
                </span>
              )}
              {isFallbackMode && (
                <span className="rounded-full bg-slate-100 px-2.5 py-0.5 text-[11px] font-medium text-slate-500">
                  Curated Offline Catalog
                </span>
              )}
              {syncNotice && (
                <span className="rounded-full bg-amber-50 border border-amber-200 px-2.5 py-0.5 text-[11px] font-medium text-amber-700">
                  {syncNotice}
                </span>
              )}
            </div>

            {hasSearched && (
              <button
                type="button"
                onClick={handleResetSearchAndFilters}
                className="inline-flex items-center gap-1 font-semibold text-indigo-600 hover:text-indigo-800 cursor-pointer"
              >
                <RotateCcw className="h-3.5 w-3.5" />
                <span>Reset</span>
              </button>
            )}
          </div>
        )}

        {/* Inline Error State with Retry Button */}
        {error && !isLoading && (
          <div
            role="alert"
            className="rounded-2xl border border-rose-200 bg-rose-50 p-6 text-rose-900 shadow-xs"
          >
            <div className="flex flex-col gap-4 sm:flex-row sm:items-center sm:justify-between">
              <div className="flex items-start gap-3">
                <div className="rounded-xl bg-rose-100 p-2.5 text-rose-600 shrink-0">
                  <AlertCircle className="h-5 w-5" />
                </div>
                <div>
                  <h2 className="text-sm font-bold text-rose-900">
                    Failed to fetch search results
                  </h2>
                  <p className="mt-1 text-xs text-rose-700 leading-relaxed">
                    {error}
                  </p>
                </div>
              </div>

              <div className="flex flex-wrap items-center gap-2 shrink-0">
                <button
                  type="button"
                  onClick={() => executeSearch(activeQuery, false)}
                  className="inline-flex items-center gap-1.5 rounded-xl bg-rose-600 px-4 py-2 text-xs font-semibold text-white hover:bg-rose-700 transition-colors cursor-pointer shadow-xs"
                >
                  <RefreshCw className="h-3.5 w-3.5" />
                  <span>Retry Search</span>
                </button>
                <button
                  type="button"
                  onClick={handleLoadCuratedFallback}
                  className="inline-flex items-center gap-1.5 rounded-xl border border-rose-200 bg-white px-3.5 py-2 text-xs font-semibold text-rose-700 hover:bg-rose-100/60 transition-colors cursor-pointer"
                >
                  <BookOpen className="h-3.5 w-3.5" />
                  <span>Browse Curated Catalog</span>
                </button>
              </div>
            </div>
          </div>
        )}

        {/* Loading Skeleton Grid */}
        {isLoading ? (
          <div
            aria-label="Loading resources"
            className="grid grid-cols-1 gap-5 sm:grid-cols-2 lg:grid-cols-3 animate-pulse"
          >
            {[1, 2, 3, 4, 5, 6].map((idx) => (
              <div
                key={idx}
                className="flex flex-col justify-between rounded-2xl border border-slate-200 bg-white p-5 shadow-xs space-y-4"
              >
                <div className="space-y-3">
                  <div className="flex items-center justify-between">
                    <div className="h-5 w-24 rounded-md bg-slate-200" />
                    <div className="h-5 w-20 rounded-full bg-slate-200" />
                  </div>
                  <div className="h-3.5 w-32 rounded bg-slate-100" />
                  <div className="space-y-2">
                    <div className="h-4 w-full rounded bg-slate-200" />
                    <div className="h-4 w-3/4 rounded bg-slate-200" />
                  </div>
                  <div className="h-3 w-full rounded bg-slate-100" />
                </div>
                <div className="space-y-3 pt-3 border-t border-slate-100">
                  <div className="flex items-center justify-between">
                    <div className="h-3.5 w-28 rounded bg-slate-100" />
                    <div className="h-3.5 w-10 rounded bg-slate-100" />
                  </div>
                  <div className="flex gap-2">
                    <div className="h-8 flex-1 rounded-lg bg-slate-200" />
                    <div className="h-8 flex-1 rounded-lg bg-slate-200" />
                  </div>
                </div>
              </div>
            ))}
          </div>
        ) : !error && filteredResources.length === 0 ? (
          /* Empty Search Results State */
          <div className="flex flex-col items-center justify-center rounded-2xl border border-slate-200 bg-white p-12 text-center shadow-xs">
            <div className="mb-4 rounded-full bg-slate-100 p-4 text-slate-400">
              <BookOpen className="h-8 w-8" />
            </div>
            <h2 className="text-lg font-bold text-slate-900">
              No matching resources found
            </h2>
            <p className="mt-1.5 max-w-md text-sm text-slate-500">
              {selectedDifficulty !== "All" && resources.length > 0
                ? `No ${selectedDifficulty} resources matched this search. Try switching to All difficulties.`
                : activeQuery
                  ? `We couldn't find courses matching "${activeQuery}". Try a broader computer science topic or reset your filters.`
                  : "No learning resources matched your current filters."}
            </p>
            <div className="mt-6 flex flex-wrap items-center justify-center gap-3">
              {selectedDifficulty !== "All" && resources.length > 0 && (
                <button
                  type="button"
                  onClick={() => setSelectedDifficulty("All")}
                  className="inline-flex items-center gap-1.5 rounded-xl border border-indigo-200 bg-indigo-50 px-4 py-2 text-xs font-semibold text-indigo-700 hover:bg-indigo-100 transition-colors cursor-pointer"
                >
                  <span>Show All Difficulties</span>
                </button>
              )}
              <button
                type="button"
                onClick={handleResetSearchAndFilters}
                className="inline-flex items-center gap-1.5 rounded-xl bg-indigo-600 px-4 py-2 text-xs font-semibold text-white hover:bg-indigo-700 transition-colors cursor-pointer shadow-xs"
              >
                <RotateCcw className="h-3.5 w-3.5" />
                <span>Reset Search &amp; Filters</span>
              </button>
            </div>
          </div>
        ) : !error ? (
          /* Responsive Resource Cards Grid */
          <section
            aria-label="Learning resources grid"
            className="grid grid-cols-1 gap-5 sm:grid-cols-2 lg:grid-cols-3"
          >
            {filteredResources.map((resource) => {
              const status = getResourceProgressStatus(progressMap, resource);
              const badgeCfg = PROGRESS_BADGE_CONFIG[status];
              const hasValidUrl = Boolean(resource.url && resource.url !== "#");

              return (
                <article
                  key={resource.id}
                  className={`flex flex-col justify-between rounded-2xl bg-white p-5 border transition-all shadow-xs hover:shadow-md ${
                    status === "completed"
                      ? "border-emerald-200/90 bg-emerald-50/10"
                      : status === "started"
                        ? "border-amber-200/90 bg-amber-50/10"
                        : "border-slate-200 hover:border-indigo-200"
                  }`}
                >
                  <div>
                    {/* Top Badges Row */}
                    <div className="flex flex-wrap items-center justify-between gap-2 mb-3">
                      <div className="flex flex-wrap items-center gap-1.5">
                        <span
                          className={`text-[11px] font-semibold px-2 py-0.5 rounded border ${DIFFICULTY_BADGE_STYLES[resource.difficulty]}`}
                        >
                          {resource.difficulty}
                        </span>
                        <span
                          className={`inline-flex items-center gap-1 text-[11px] font-semibold px-2 py-0.5 rounded-full border ${badgeCfg.className}`}
                        >
                          {status === "completed" ? (
                            <CheckCircle2 className="h-3 w-3 text-emerald-600" />
                          ) : status === "started" ? (
                            <Clock className="h-3 w-3 text-amber-600" />
                          ) : (
                            <Circle className="h-3 w-3 text-slate-400" />
                          )}
                          <span>{badgeCfg.label}</span>
                        </span>
                      </div>

                      {hasValidUrl && (
                        <a
                          href={resource.url}
                          target="_blank"
                          rel="noopener noreferrer"
                          aria-label={`Open ${resource.title} in new tab`}
                          title="Open external resource"
                          className="rounded-lg p-1.5 text-slate-400 hover:bg-indigo-50 hover:text-indigo-600 transition-colors"
                        >
                          <ExternalLink className="h-4 w-4" />
                        </a>
                      )}
                    </div>

                    {/* Category */}
                    <span className="block text-[11px] font-semibold uppercase tracking-wider text-indigo-600 mb-1">
                      {resource.category}
                    </span>

                    {/* Title */}
                    <h2 className="text-sm sm:text-base font-bold text-slate-900 leading-snug line-clamp-2">
                      {resource.title}
                    </h2>

                    {resource.description && (
                      <p className="mt-2 text-xs text-slate-500 line-clamp-2 leading-relaxed">
                        {resource.description}
                      </p>
                    )}
                  </div>

                  {/* Metadata & Interactive Controls */}
                  <div className="mt-4 pt-3 border-t border-slate-100 space-y-3">
                    <div className="flex items-center justify-between text-xs text-slate-500 gap-2">
                      <span className="truncate font-medium" title={resource.provider}>
                        {resource.provider}
                      </span>
                      <div className="flex items-center gap-3 shrink-0">
                        <span className="font-semibold text-slate-700 flex items-center gap-1">
                          <Star className="h-3.5 w-3.5 fill-amber-400 text-amber-400" />
                          {resource.rating.toFixed(1)}
                        </span>
                        {hasValidUrl && (
                          <a
                            href={resource.url}
                            target="_blank"
                            rel="noopener noreferrer"
                            className="inline-flex items-center gap-1 font-semibold text-indigo-600 hover:text-indigo-800 transition-colors"
                          >
                            <span>Visit</span>
                            <ExternalLink className="h-3 w-3" />
                          </a>
                        )}
                      </div>
                    </div>

                    {/* Mark Started / Completed Progress Buttons */}
                    <div className="flex items-center gap-2">
                      <button
                        type="button"
                        onClick={() => handleSetProgress(resource, "started")}
                        aria-pressed={status === "started"}
                        className={`flex-1 inline-flex items-center justify-center gap-1.5 rounded-xl px-3 py-2 text-xs font-semibold border transition-all cursor-pointer ${
                          status === "started"
                            ? "bg-amber-500 text-white border-amber-500 shadow-xs"
                            : "bg-amber-50/70 text-amber-800 border-amber-200 hover:bg-amber-100"
                        }`}
                      >
                        <Clock className="h-3.5 w-3.5" />
                        <span>{status === "started" ? "Started" : "Mark Started"}</span>
                      </button>

                      <button
                        type="button"
                        onClick={() => handleSetProgress(resource, "completed")}
                        aria-pressed={status === "completed"}
                        className={`flex-1 inline-flex items-center justify-center gap-1.5 rounded-xl px-3 py-2 text-xs font-semibold border transition-all cursor-pointer ${
                          status === "completed"
                            ? "bg-emerald-600 text-white border-emerald-600 shadow-xs"
                            : "bg-emerald-50/70 text-emerald-800 border-emerald-200 hover:bg-emerald-100"
                        }`}
                      >
                        <CheckCircle2 className="h-3.5 w-3.5" />
                        <span>{status === "completed" ? "Completed" : "Mark Completed"}</span>
                      </button>

                      {status !== "not_started" && (
                        <button
                          type="button"
                          onClick={() => handleSetProgress(resource, "not_started")}
                          title="Reset to Not Started"
                          aria-label={`Reset ${resource.title} to Not Started`}
                          className="inline-flex items-center justify-center rounded-xl border border-slate-200 bg-white p-2 text-slate-500 hover:bg-slate-100 hover:text-slate-700 transition-colors cursor-pointer"
                        >
                          <RotateCcw className="h-3.5 w-3.5" />
                        </button>
                      )}
                    </div>
                  </div>
                </article>
              );
            })}
          </section>
        ) : null}
      </div>
    </main>
  );
}
