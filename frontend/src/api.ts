import type {
  CheckinItem,
  CoachPlan,
  DailyHistoryResponse,
  DashboardOverview,
  UserProfile,
} from "./types";

async function request<T>(url: string, init?: RequestInit): Promise<T> {
  const res = await fetch(url, init);
  if (!res.ok) {
    let msg = `HTTP ${res.status}`;
    try {
      const err = await res.json();
      msg = err.detail || err.message || msg;
    } catch {
      // ignore non-json body
    }
    throw new Error(msg);
  }
  return res.json() as Promise<T>;
}

export const api = {
  getOverview: (days = 60) => request<DashboardOverview>(`/api/dashboard/overview?days=${days}`),
  getDailyHistory: (days = 30) => request<DailyHistoryResponse>(`/api/dashboard/history?days=${days}`),

  getWorkoutDetail: (id: string) => request<{ workout: any; sets: any[] }>(`/api/workouts/${encodeURIComponent(id)}`),
  updateWorkoutRir: (workoutId: string, rir: number | null) =>
    request<any>(`/api/workouts/${encodeURIComponent(workoutId)}/rir`, {
      method: "PATCH",
      headers: { "Content-Type": "application/json" },
      body: JSON.stringify({ rir }),
    }),
  updateSetRir: (workoutId: string, setId: number, rir: number | null) =>
    request<any>(`/api/workouts/${encodeURIComponent(workoutId)}/sets/${setId}/rir`, {
      method: "PATCH",
      headers: { "Content-Type": "application/json" },
      body: JSON.stringify({ rir }),
    }),

  seedDemo: () => request<{ status: string; workouts_synced: number; health_days_seeded: number }>("/api/demo/seed", { method: "POST" }),
  clearDemo: () => request<{ status: string }>("/api/demo/clear", { method: "POST" }),

  syncOpenGym: () => request<any>("/api/sync/opengym", { method: "POST" }),
  uploadOpenGymJson: (file: File) => {
    const fd = new FormData();
    fd.append("file", file);
    return request<any>("/api/sync/opengym/import", { method: "POST", body: fd });
  },
  uploadHealthJson: (file: File) => {
    const fd = new FormData();
    fd.append("file", file);
    return request<any>("/api/sync/health/import", { method: "POST", body: fd });
  },
  uploadWeightFile: (file: File) => {
    const fd = new FormData();
    fd.append("file", file);
    return request<any>("/api/sync/weight/import", { method: "POST", body: fd });
  },
  addWeightEntry: (payload: { date: string; weight_kg: number; body_fat_pct?: number | null }) =>
    request<any>("/api/sync/weight/entry", {
      method: "POST",
      headers: { "Content-Type": "application/json" },
      body: JSON.stringify(payload),
    }),
  getSyncStatus: () => request<any>("/api/sync/status"),
  getDiagnostics: (liveGoogle = true) => request<any>(`/api/sync/diagnostics?live_google=${liveGoogle}`),
  getGoogleAuthUrl: () => request<{ url: string }>("/api/sync/google/auth-url"),
  syncGoogleHealth: (days = 60) => request<any>(`/api/sync/google/sync?days=${days}`, { method: "POST" }),

  sendVoiceCheckin: (blob: Blob) => {
    const fd = new FormData();
    fd.append("audio", blob, "checkin.webm");
    return request<CheckinItem>("/api/coach/voice-checkin", { method: "POST", body: fd });
  },
  sendTextCheckin: (text: string) =>
    request<CheckinItem>("/api/coach/text-checkin", {
      method: "POST",
      headers: { "Content-Type": "application/json" },
      body: JSON.stringify({ text }),
    }),
  getCheckins: () => request<CheckinItem[]>("/api/coach/checkins"),
  generateWeeklyPlan: (days_available: number, focus: string) =>
    request<CoachPlan>("/api/coach/weekly-plan", {
      method: "POST",
      headers: { "Content-Type": "application/json" },
      body: JSON.stringify({ days_available, focus }),
    }),

  updateProfile: (profile: UserProfile) =>
    request<UserProfile>("/api/profile", {
      method: "PUT",
      headers: { "Content-Type": "application/json" },
      body: JSON.stringify(profile),
    }),
};
