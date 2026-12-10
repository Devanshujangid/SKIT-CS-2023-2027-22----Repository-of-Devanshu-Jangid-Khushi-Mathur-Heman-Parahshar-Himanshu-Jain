import { describe, it, expect, vi, beforeEach, afterEach } from "vitest";
import { render, screen, fireEvent, waitFor, within } from "@testing-library/react";
import React from "react";
import ResourcesPage from "./page";
import DashboardPage from "../page";
import { RESOURCE_PROGRESS_STORAGE_KEY } from "@/lib/resources";

const mockGetToken = vi.fn(async () => "test-clerk-jwt");
const mockPush = vi.fn();

vi.mock("@clerk/nextjs", () => ({
  useAuth: () => ({
    getToken: mockGetToken,
    isLoaded: true,
    isSignedIn: true,
  }),
  useUser: () => ({
    user: { firstName: "Devanshu", username: "devanshu" },
    isLoaded: true,
  }),
  UserButton: () => <div data-testid="clerk-user-button" />,
}));

vi.mock("next/navigation", () => ({
  usePathname: () => "/dashboard/resources",
  useRouter: () => ({ push: mockPush }),
}));

vi.mock("next/link", () => ({
  default: ({
    href,
    children,
    ...props
  }: React.AnchorHTMLAttributes<HTMLAnchorElement> & { href: string }) => (
    <a href={href} {...props}>
      {children}
    </a>
  ),
}));

vi.mock("@/components/DashboardNav", () => ({
  default: () => <nav data-testid="dashboard-nav">DashboardNav</nav>,
}));

vi.mock("@/components/TaskExecutionModal", () => ({
  default: () => null,
}));
vi.mock("@/components/AdaptiveScheduleBanner", () => ({
  default: () => null,
}));
vi.mock("@/components/FocusWeakTopicsWidget", () => ({
  default: () => null,
}));
vi.mock("@/components/E2EFlowTestModal", () => ({
  default: () => null,
}));
vi.mock("@/components/GoalTrackingModal", () => ({
  default: () => null,
}));

describe("/dashboard/resources discovery & progress flow", () => {
  beforeEach(() => {
    window.localStorage.clear();
    vi.clearAllMocks();
  });

  afterEach(() => {
    vi.unstubAllGlobals();
  });

  it("loads default resources, searches a topic, filters by difficulty, updates progress, and reflects progress on /dashboard", async () => {
    const searchResults = [
      {
        id: "course-2",
        title: "Operating Systems and You: Becoming a Tech Support Pro",
        provider: "Google",
        difficulty: "Beginner",
        rating: 4.8,
        category: "Operating Systems",
        url: "https://www.coursera.org/learn/operating-systems",
      },
      {
        id: "course-1",
        title: "Data Structures and Algorithms Specialization",
        provider: "UC San Diego & HSE University",
        difficulty: "Intermediate",
        rating: 4.8,
        category: "Data Structures",
        url: "https://www.coursera.org/specializations/data-structures-algorithms",
      },
      {
        id: "res-4",
        title: "Algorithms, Part I",
        provider: "Princeton University",
        difficulty: "Advanced",
        rating: 4.9,
        category: "Algorithms",
        url: "https://www.coursera.org/learn/algorithms-part1",
      },
    ];

    const fetchMock = vi.fn(async (input: RequestInfo | URL, init?: RequestInit) => {
      const url = String(input);
      if (url.includes("/api/v1/resources/search")) {
        return new Response(
          JSON.stringify({ success: true, count: searchResults.length, resources: searchResults }),
          { status: 200, headers: { "Content-Type": "application/json" } }
        );
      }
      if (url.includes("/api/v1/resources/") && url.endsWith("/progress")) {
        return new Response(JSON.stringify({ success: true }), {
          status: 200,
          headers: { "Content-Type": "application/json" },
        });
      }
      if (url.includes("/api/v1/recommendations")) {
        return new Response(
          JSON.stringify({ success: true, recommendations: searchResults }),
          { status: 200, headers: { "Content-Type": "application/json" } }
        );
      }
      if (url.includes("/api/v1/plans/adaptive-status")) {
        return new Response(JSON.stringify({ success: true, needs_rebalance: false }), {
          status: 200,
          headers: { "Content-Type": "application/json" },
        });
      }
      if (url.includes("/api/v1/plans/weak-topics")) {
        return new Response(JSON.stringify({ success: true, weak_topics: [] }), {
          status: 200,
          headers: { "Content-Type": "application/json" },
        });
      }
      if (url.includes("/api/v1/plans")) {
        return new Response(JSON.stringify({ success: true, plans: [] }), {
          status: 200,
          headers: { "Content-Type": "application/json" },
        });
      }
      if (url.includes("/api/v1/analytics/summary") || url.includes("/api/v1/profile")) {
        return new Response(JSON.stringify({ success: true }), {
          status: 200,
          headers: { "Content-Type": "application/json" },
        });
      }
      return new Response(JSON.stringify({ success: true }), {
        status: 200,
        headers: { "Content-Type": "application/json" },
      });
    });

    vi.stubGlobal("fetch", fetchMock);

    // 1. Render /dashboard/resources
    const { unmount } = render(<ResourcesPage />);

    // Initial load completes and renders cards
    await waitFor(() => {
      expect(
        screen.getByText("Operating Systems and You: Becoming a Tech Support Pro")
      ).toBeInTheDocument();
    });

    // 2. Search a topic
    const searchInput = screen.getByLabelText("Search learning resources by topic");
    fireEvent.change(searchInput, { target: { value: "Operating Systems" } });
    fireEvent.click(screen.getByRole("button", { name: /Search Resources/i }));

    await waitFor(() => {
      expect(fetchMock).toHaveBeenCalledWith(
        expect.stringContaining("/api/v1/resources/search?query=Operating%20Systems"),
        expect.objectContaining({
          headers: expect.objectContaining({
            Authorization: "Bearer test-clerk-jwt",
          }),
        })
      );
    });

    // 3. Toggle difficulty filters
    const filterGroup = screen.getByRole("group", { name: /Filter by difficulty/i });
    fireEvent.click(within(filterGroup).getByRole("button", { name: /Beginner/i }));
    expect(
      screen.getByText("Operating Systems and You: Becoming a Tech Support Pro")
    ).toBeInTheDocument();
    expect(
      screen.queryByText("Data Structures and Algorithms Specialization")
    ).not.toBeInTheDocument();

    fireEvent.click(within(filterGroup).getByRole("button", { name: /Intermediate/i }));
    expect(
      screen.getByText("Data Structures and Algorithms Specialization")
    ).toBeInTheDocument();
    expect(
      screen.queryByText("Operating Systems and You: Becoming a Tech Support Pro")
    ).not.toBeInTheDocument();

    fireEvent.click(within(filterGroup).getByRole("button", { name: /^All/i }));
    expect(screen.getByText("Algorithms, Part I")).toBeInTheDocument();

    // 4. Mark Started on course-1 and Mark Completed on course-2
    const osCard = screen
      .getByText("Operating Systems and You: Becoming a Tech Support Pro")
      .closest("article")!;
    const dsaCard = screen
      .getByText("Data Structures and Algorithms Specialization")
      .closest("article")!;

    fireEvent.click(within(dsaCard).getByRole("button", { name: /Mark Started/i }));
    fireEvent.click(within(osCard).getByRole("button", { name: /Mark Completed/i }));

    await waitFor(() => {
      expect(screen.getByText("1 Completed")).toBeInTheDocument();
      expect(screen.getByText("1 Started")).toBeInTheDocument();
    });

    // Verify localStorage persistence
    const stored = JSON.parse(
      window.localStorage.getItem(RESOURCE_PROGRESS_STORAGE_KEY) || "{}"
    );
    expect(stored["course-1"]?.status).toBe("started");
    expect(stored["course-2"]?.status).toBe("completed");

    // Verify backend progress endpoint call with Clerk JWT
    expect(fetchMock).toHaveBeenCalledWith(
      expect.stringContaining("/api/v1/resources/course-2/progress"),
      expect.objectContaining({
        method: "POST",
        headers: expect.objectContaining({
          Authorization: "Bearer test-clerk-jwt",
        }),
      })
    );

    unmount();

    // 5. Navigate to /dashboard and verify Resource Progress summary & badges render
    render(<DashboardPage />);

    await waitFor(() => {
      expect(screen.getByText("Recommended Resources")).toBeInTheDocument();
    });

    expect(screen.getByText("1 Completed")).toBeInTheDocument();
    expect(screen.getByText("1 In Progress")).toBeInTheDocument();
    expect(screen.getByRole("link", { name: /Browse All Resources/i })).toHaveAttribute(
      "href",
      "/dashboard/resources"
    );

    const recSection = document.getElementById("recommendations-section")!;
    expect(recSection).toHaveClass("print:hidden");
    expect(within(recSection).getByText("Completed")).toBeInTheDocument();
    expect(within(recSection).getByText("Started")).toBeInTheDocument();
  });

  it("renders inline error state with retry button when search fails", async () => {
    let callCount = 0;
    const fetchMock = vi.fn(async () => {
      callCount += 1;
      // Call 1 is initial load -> return defaults; Call 2 is explicit search -> fail; Call 3 is retry -> succeed
      if (callCount === 2) {
        return new Response(JSON.stringify({ detail: "Search service unavailable" }), {
          status: 503,
          headers: { "Content-Type": "application/json" },
        });
      }
      return new Response(
        JSON.stringify({
          success: true,
          resources: [
            {
              id: "course-4",
              title: "Database Management Essentials",
              provider: "University of Colorado System",
              difficulty: "Beginner",
              rating: 4.7,
              category: "Databases",
              url: "https://www.coursera.org/learn/database-management",
            },
          ],
        }),
        { status: 200, headers: { "Content-Type": "application/json" } }
      );
    });

    vi.stubGlobal("fetch", fetchMock);

    render(<ResourcesPage />);

    await waitFor(() => {
      expect(screen.getByText("Database Management Essentials")).toBeInTheDocument();
    });

    const searchInput = screen.getByLabelText("Search learning resources by topic");
    fireEvent.change(searchInput, { target: { value: "Databases" } });
    fireEvent.click(screen.getByRole("button", { name: /Search Resources/i }));

    await waitFor(() => {
      expect(screen.getByRole("alert")).toBeInTheDocument();
      expect(screen.getByText("Search service unavailable")).toBeInTheDocument();
    });

    fireEvent.click(screen.getByRole("button", { name: /Retry Search/i }));

    await waitFor(() => {
      expect(screen.queryByRole("alert")).not.toBeInTheDocument();
      expect(screen.getByText("Database Management Essentials")).toBeInTheDocument();
    });
  });
});
