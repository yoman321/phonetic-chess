import { afterEach, beforeEach, describe, expect, it, vi } from "vitest";
import { act, cleanup, fireEvent, render, screen } from "@testing-library/react";
import { MemoryRouter, Route, Routes } from "react-router-dom";

const api = vi.hoisted(() => ({ current: {} }));
vi.mock("../../api", () => ({
  createSession: (...a) => api.current.createSession(...a),
}));

import CreateGameModal from "./CreateGameModal";

function renderModal() {
  return render(
    <MemoryRouter initialEntries={["/"]}>
      <Routes>
        <Route path="/" element={<CreateGameModal onClose={() => {}} />} />
        <Route
          path="/sessionId/:sessionId"
          element={<div data-testid="game-route" />}
        />
      </Routes>
    </MemoryRouter>,
  );
}

beforeEach(() => {
  sessionStorage.clear();
  api.current = {
    createSession: vi.fn().mockImplementation(async (color) => ({
      id: "game1234",
      color,
      playerToken: "tok",
      aiColor: null,
    })),
  };
});

afterEach(() => {
  cleanup();
  vi.clearAllMocks();
});

/* plans/single-player-ai.md, G15. */
describe("single-player-ai G15 — picking an opponent", () => {
  it("Play the AI then Black creates an AI game and enters it at once", async () => {
    renderModal();
    fireEvent.click(screen.getByText("Play the AI"));
    await act(async () => fireEvent.click(screen.getByText("Black")));

    expect(api.current.createSession).toHaveBeenCalledTimes(1);
    expect(api.current.createSession).toHaveBeenCalledWith("black", "ai");
    expect(screen.getByTestId("game-route")).toBeTruthy();
    expect(screen.queryByText(/Share this URL/)).toBeNull();
  });

  it("White alone creates a game for two and shows the share URL", async () => {
    renderModal();
    await act(async () => fireEvent.click(screen.getByText("White")));

    expect(api.current.createSession).toHaveBeenCalledTimes(1);
    expect(api.current.createSession).toHaveBeenCalledWith("white", "human");
    expect(screen.getByText(/Share this URL/)).toBeTruthy();
  });
});
