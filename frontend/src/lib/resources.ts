import { API_BASE_URL } from "@/lib/api";

export type DifficultyLevel = "Beginner" | "Intermediate" | "Advanced";

export type ResourceProgressStatus = "not_started" | "started" | "completed";

export interface LearningResource {
  id: string;
  title: string;
  provider: string;
  difficulty: DifficultyLevel;
  rating: number;
  category: string;
  url: string;
  description?: string;
}

export interface ResourceProgressEntry {
  id: string;
  status: ResourceProgressStatus;
  title: string;
  url: string;
  updatedAt: string;
}

export type ResourceProgressMap = Record<string, ResourceProgressEntry>;

export const RESOURCE_PROGRESS_STORAGE_KEY = "slp_resource_progress";
export const RESOURCE_PROGRESS_EVENT = "slp_resource_progress_updated";

export const DEFAULT_RESOURCES: LearningResource[] = [
  {
    id: "course-1",
    title: "Data Structures and Algorithms Specialization",
    provider: "UC San Diego & HSE University",
    difficulty: "Intermediate",
    rating: 4.8,
    category: "Data Structures",
    url: "https://www.coursera.org/specializations/data-structures-algorithms",
    description: "Master algorithmic programming techniques, graphs, strings, and NP-complete problems.",
  },
  {
    id: "course-2",
    title: "Operating Systems and You: Becoming a Tech Support Pro",
    provider: "Google",
    difficulty: "Beginner",
    rating: 4.8,
    category: "Operating Systems",
    url: "https://www.coursera.org/learn/operating-systems",
    description: "Explore processes, file systems, permissions, and system administration fundamentals.",
  },
  {
    id: "course-3",
    title: "Computer Communications Specialization",
    provider: "University of Colorado Boulder",
    difficulty: "Intermediate",
    rating: 4.6,
    category: "Computer Networks",
    url: "https://www.coursera.org/specializations/computer-communications",
    description: "Deep dive into TCP/IP packet switching, routing protocols, and network security.",
  },
  {
    id: "course-4",
    title: "Database Management Essentials",
    provider: "University of Colorado System",
    difficulty: "Beginner",
    rating: 4.7,
    category: "Databases",
    url: "https://www.coursera.org/learn/database-management",
    description: "Design relational schemas, write analytical SQL queries, and understand normalization.",
  },
  {
    id: "course-5",
    title: "Machine Learning Specialization",
    provider: "DeepLearning.AI & Stanford",
    difficulty: "Beginner",
    rating: 4.9,
    category: "Machine Learning",
    url: "https://www.coursera.org/specializations/machine-learning-introduction",
    description: "Build supervised and unsupervised models with modern neural networks and decision trees.",
  },
  {
    id: "course-6",
    title: "AWS Fundamentals: Building Serverless Applications",
    provider: "Amazon Web Services",
    difficulty: "Intermediate",
    rating: 4.7,
    category: "Cloud Computing",
    url: "https://www.coursera.org/learn/aws-fundamentals-building-serverless-applications",
    description: "Architect scalable serverless APIs and event-driven cloud backends.",
  },
  {
    id: "res-4",
    title: "Algorithms, Part I",
    provider: "Princeton University",
    difficulty: "Advanced",
    rating: 4.9,
    category: "Algorithms",
    url: "https://www.coursera.org/learn/algorithms-part1",
    description: "Rigorous study of union-find, priority queues, balanced search trees, and sorting.",
  },
  {
    id: "res-5",
    title: "Software Engineering: Introduction",
    provider: "University of British Columbia",
    difficulty: "Beginner",
    rating: 4.5,
    category: "Software Engineering",
    url: "https://www.coursera.org/learn/software-engineering-introduction",
    description: "Learn agile software specification, modular architecture, and automated testing.",
  },
  {
    id: "res-6",
    title: "Distributed Systems & Cloud Architecture",
    provider: "University of Illinois Urbana-Champaign",
    difficulty: "Advanced",
    rating: 4.8,
    category: "Distributed Systems",
    url: "https://www.coursera.org/learn/cloud-computing",
    description: "Consensus protocols, Paxos/Raft, MapReduce, and fault-tolerant storage systems.",
  },
];

function slugifyResourceKey(value: string): string {
  return value
    .toLowerCase()
    .trim()
    .replace(/[^a-z0-9]+/g, "-")
    .replace(/^-+|-+$/g, "")
    .slice(0, 64);
}

function normalizeUrlKey(url: string): string {
  return url.trim().toLowerCase().replace(/\/+$/, "");
}

export function normalizeDifficulty(raw: unknown): DifficultyLevel {
  const diffStr = String(raw || "Beginner").toLowerCase();
  if (diffStr.includes("adv")) return "Advanced";
  if (diffStr.includes("inter")) return "Intermediate";
  return "Beginner";
}

export function normalizeResource(item: Record<string, unknown>, index = 0): LearningResource {
  const title = String(
    item.title || item.course_name || item["Course Name"] || item.name || "Recommended Course"
  ).trim();
  const provider = String(
    item.provider || item.platform || item.university || item["University"] || "Coursera"
  ).trim();
  const difficulty = normalizeDifficulty(
    item.difficulty || item.difficulty_level || item["Difficulty Level"]
  );

  const rawRating = item.rating ?? item.course_rating ?? item["Course Rating"];
  const parsedRating =
    typeof rawRating === "number"
      ? rawRating
      : parseFloat(String(rawRating ?? "")) || 4.7;

  const rawCategory =
    item.category || item.subject || item.skills || item["Skills"] || "Curated Resource";
  const category =
    typeof rawCategory === "string" && rawCategory.trim()
      ? rawCategory.split(",")[0].trim()
      : "Curated Resource";

  const url = String(
    item.url || item.course_url || item["Course URL"] || item.link || "#"
  ).trim();

  const description =
    typeof item.description === "string" && item.description.trim()
      ? item.description.trim()
      : typeof item["Course Description"] === "string"
        ? item["Course Description"].trim()
        : undefined;

  // Prefer explicit backend ID, otherwise match known catalog entry or generate a stable deterministic ID
  let resolvedId = item.id ? String(item.id).trim() : "";
  if (!resolvedId) {
    const urlNorm = normalizeUrlKey(url);
    const titleNorm = title.toLowerCase();
    const matchedDefault = DEFAULT_RESOURCES.find(
      (def) =>
        (urlNorm && urlNorm !== "#" && normalizeUrlKey(def.url) === urlNorm) ||
        def.title.toLowerCase() === titleNorm
    );
    resolvedId = matchedDefault
      ? matchedDefault.id
      : `res-${slugifyResourceKey(title) || index + 1}`;
  }

  return {
    id: resolvedId,
    title,
    provider,
    difficulty,
    rating: Number(Math.min(5, Math.max(0, parsedRating)).toFixed(1)),
    category,
    url,
    description,
  };
}

export function loadResourceProgress(): ResourceProgressMap {
  if (typeof window === "undefined") return {};
  try {
    const raw = window.localStorage.getItem(RESOURCE_PROGRESS_STORAGE_KEY);
    if (!raw) return {};
    const parsed = JSON.parse(raw);
    if (!parsed || typeof parsed !== "object" || Array.isArray(parsed)) return {};

    const cleaned: ResourceProgressMap = {};
    for (const [key, val] of Object.entries(parsed)) {
      if (val && typeof val === "object") {
        const record = val as Record<string, unknown>;
        const status = record.status;
        if (status === "started" || status === "completed" || status === "not_started") {
          cleaned[key] = {
            id: typeof record.id === "string" ? record.id : key,
            status,
            title: typeof record.title === "string" ? record.title : "",
            url: typeof record.url === "string" ? record.url : "",
            updatedAt:
              typeof record.updatedAt === "string"
                ? record.updatedAt
                : new Date().toISOString(),
          };
        }
      } else if (val === "started" || val === "completed" || val === "not_started") {
        cleaned[key] = {
          id: key,
          status: val,
          title: "",
          url: "",
          updatedAt: new Date().toISOString(),
        };
      }
    }
    return cleaned;
  } catch {
    return {};
  }
}

export function saveResourceProgress(progressMap: ResourceProgressMap): void {
  if (typeof window === "undefined") return;
  try {
    window.localStorage.setItem(RESOURCE_PROGRESS_STORAGE_KEY, JSON.stringify(progressMap));
    window.dispatchEvent(new CustomEvent(RESOURCE_PROGRESS_EVENT));
  } catch (err) {
    console.warn("Could not persist resource progress to localStorage:", err);
  }
}

export function getResourceProgressStatus(
  progressMap: ResourceProgressMap,
  resource: Pick<LearningResource, "id" | "title" | "url">
): ResourceProgressStatus {
  const direct = progressMap[resource.id];
  if (direct) return direct.status;

  const urlNorm = normalizeUrlKey(resource.url);
  const titleNorm = resource.title.trim().toLowerCase();

  const matched = Object.values(progressMap).find(
    (entry) =>
      (urlNorm && urlNorm !== "#" && entry.url && normalizeUrlKey(entry.url) === urlNorm) ||
      (titleNorm && entry.title && entry.title.trim().toLowerCase() === titleNorm)
  );

  return matched ? matched.status : "not_started";
}

export function updateProgressMap(
  current: ResourceProgressMap,
  resource: Pick<LearningResource, "id" | "title" | "url">,
  status: ResourceProgressStatus
): ResourceProgressMap {
  const next: ResourceProgressMap = { ...current };
  const urlNorm = normalizeUrlKey(resource.url);
  const titleNorm = resource.title.trim().toLowerCase();

  // Clean up any alias keys pointing to the same URL/title so counts remain accurate
  for (const [key, entry] of Object.entries(next)) {
    if (
      key !== resource.id &&
      ((urlNorm && urlNorm !== "#" && entry.url && normalizeUrlKey(entry.url) === urlNorm) ||
        (titleNorm && entry.title && entry.title.trim().toLowerCase() === titleNorm))
    ) {
      delete next[key];
    }
  }

  if (status === "not_started") {
    delete next[resource.id];
  } else {
    next[resource.id] = {
      id: resource.id,
      status,
      title: resource.title,
      url: resource.url,
      updatedAt: new Date().toISOString(),
    };
  }

  return next;
}

export function getResourceProgressStats(progressMap: ResourceProgressMap): {
  completedCount: number;
  startedCount: number;
  trackedCount: number;
} {
  let completedCount = 0;
  let startedCount = 0;

  for (const entry of Object.values(progressMap)) {
    if (entry.status === "completed") completedCount += 1;
    else if (entry.status === "started") startedCount += 1;
  }

  return {
    completedCount,
    startedCount,
    trackedCount: completedCount + startedCount,
  };
}

export async function syncResourceProgressToBackend(
  resource: LearningResource,
  status: ResourceProgressStatus,
  token: string | null
): Promise<boolean> {
  if (!token) return false;

  const endpoint = `${API_BASE_URL}/api/v1/resources/${encodeURIComponent(resource.id)}/progress`;
  const payload = JSON.stringify({
    status,
    resource_id: resource.id,
    title: resource.title,
    url: resource.url,
    provider: resource.provider,
    category: resource.category,
    difficulty: resource.difficulty,
  });

  try {
    const response = await fetch(endpoint, {
      method: "POST",
      headers: {
        "Content-Type": "application/json",
        Authorization: `Bearer ${token}`,
      },
      body: payload,
    });

    if (response.ok) return true;

    if (response.status === 405) {
      const patchResponse = await fetch(endpoint, {
        method: "PATCH",
        headers: {
          "Content-Type": "application/json",
          Authorization: `Bearer ${token}`,
        },
        body: payload,
      });
      return patchResponse.ok;
    }

    return false;
  } catch {
    return false;
  }
}
