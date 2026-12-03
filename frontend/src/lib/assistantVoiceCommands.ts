export function detectAssistantVoiceCommand(
  query: string
): string | null {
  const normalizedQuery = query
    .toLowerCase()
    .replace(/[?.!,]/g, "")
    .replace(/\s+/g, " ")
    .trim();

  const leaderboardCommands = [
    "show my leaderboard rank",
    "what is my leaderboard rank",
    "tell me my rank",
    "show leaderboard",
    "my leaderboard rank",
  ];

  const goalCommands = [
    "did i achieve my goal",
    "have i achieved my goal",
    "did i complete my goal",
    "is my goal completed",
    "check my goal",
    "show my goal status",
  ];

  if (
    leaderboardCommands.some((command) =>
      normalizedQuery.includes(command)
    )
  ) {
    return "leaderboard";
  }

  if (
    goalCommands.some((command) =>
      normalizedQuery.includes(command)
    )
  ) {
    return "goal";
  }

  return null;
}