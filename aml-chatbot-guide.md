# AML Gemini Chatbot Integration – Antigravity Implementation Guide

## Purpose and Context

This markdown file is written for an AI coding agent (Antigravity) that will modify an existing **graph‑based Anti‑Money Laundering (AML) web application**.

The goal is to add a **Gemini‑powered chatbot** that:
- Runs entirely on the **server side** (API route) when calling Gemini.
- Exposes a **React chat widget** in the dashboard UI.
- Uses a **free Gemini API key** from Google AI Studio.
- Answers questions about AML concepts, graph analytics (Neo4j, WCC, PageRank, cycles), and how to use the dashboard.

Antigravity should strictly follow the structure and code blocks in this document.

---

## Assumptions About the Project

Antigravity should assume:
- The project is a **Next.js** application (App Router preferred, Node 18+).
- The AML dashboard is a React UI (Tailwind or plain CSS is fine).
- We can add:
  - An API route at `app/api/chat/route.ts`.
  - A client‑side chat component at `components/Chatbot.tsx`.
  - A reference to the chat component in a dashboard page like `app/dashboard/page.tsx`.
- Environment variables are supported via `.env.local`.

If the project uses the **Pages Router** instead of App Router, Antigravity should adapt API route placement (e.g. `pages/api/chat.ts`) but keep the core logic identical.

---

## High‑Level Requirements for Antigravity

Antigravity must implement the following features:

1. **Gemini API integration** using the official JS client `@google/genai` and the Interactions API.
2. **Secure API route** `/api/chat` that reads `GEMINI_API_KEY` from environment variables.
3. **System prompt** that anchors the chatbot in the AML/Neo4j domain.
4. **React chat widget** that:
   - Displays user and assistant messages.
   - Sends messages via `fetch('/api/chat')`.
   - Shows a loading state while waiting for a response.
5. **Non‑breaking integration** with the existing AML dashboard (no changes to existing routes or data logic unless explicitly required).

Antigravity should prefer **TypeScript** for new files, but JavaScript is acceptable if the project is JS‑only.

---

## Step 1 – Add Dependencies

Antigravity must ensure the following dependency is installed in the project root:

```bash
npm install @google/genai
```

If the project uses `yarn` or `pnpm`, Antigravity should translate this command accordingly (`yarn add @google/genai` or `pnpm add @google/genai`).

No other new dependencies are required for the backend logic.

---

## Step 2 – Configure Environment Variable for Gemini API

Antigravity must assume the human developer will create a **Gemini API key** in Google AI Studio.

Antigravity must:
1. Create (or update) a file named `.env.local` at the project root.
2. Add the following line, leaving the actual value to be filled by the human developer:

```bash
GEMINI_API_KEY=YOUR_REAL_GEMINI_API_KEY_HERE
```

3. Ensure that **no client‑side code** reads this value directly; it must only be used on the server.
4. Confirm that the Next.js runtime can read `process.env.GEMINI_API_KEY` in server‑side files.

Antigravity must **not** hardcode the API key in any source file.

---

## Step 3 – Implement the Backend Chat API Route

Antigravity must create a **server‑side API route** that:
- Accepts POST requests with JSON `{ message: string }`.
- Calls Gemini via `@google/genai` using the Interactions API.
- Returns a JSON response `{ reply: string }`.

### 3.1 – App Router Version (`app/api/chat/route.ts`)

Antigravity must create the file `app/api/chat/route.ts` with the following content (TypeScript):

```ts
// app/api/chat/route.ts
import { NextRequest, NextResponse } from "next/server";
import { GoogleGenAI } from "@google/genai";

// Read API key from environment variables
const apiKey = process.env.GEMINI_API_KEY;

if (!apiKey) {
  throw new Error("GEMINI_API_KEY is not set in environment variables");
}

// Initialize Gemini client (Interactions API)
const ai = new GoogleGenAI({ apiKey });

// Recommended fast chat model
const MODEL = "gemini-3.5-flash";

export async function POST(req: NextRequest) {
  try {
    const body = await req.json();
    const userMessage: string = body.message ?? "";

    if (!userMessage.trim()) {
      return NextResponse.json(
        { error: "Message is required" },
        { status: 400 }
      );
    }

    // System/context prompt tying the chatbot to the AML project
    const systemPrompt =
      "You are an assistant for a graph-based Anti-Money Laundering (AML) " +
      "web application using Neo4j, Weakly Connected Components (WCC), " +
      "PageRank, and cycle detection. " +
      "You help users interpret risk scores, fraud clusters, and the " +
      "transaction monitoring dashboard. Answer clearly, concisely, and " +
      "avoid legal advice.";

    // Call Gemini Interactions API
    const interaction = await ai.interactions.create({
      model: MODEL,
      input: [
        systemPrompt + "\n\nUser: " + userMessage,
      ],
    });

    const reply = interaction.output_text ?? "No response from model.";

    return NextResponse.json({ reply });
  } catch (err: any) {
    console.error("Gemini API error:", err);
    return NextResponse.json(
      { error: "Failed to get response from Gemini" },
      { status: 500 }
    );
  }
}
```

Antigravity must not rename the exported `POST` function and must keep the route path as `/api/chat` so the frontend can call it via `/api/chat`.

### 3.2 – Pages Router Variant (If Required)

If the existing project uses the **Pages Router**, Antigravity should instead create `pages/api/chat.ts` with equivalent logic using `NextApiRequest` and `NextApiResponse`. The URL must still be `/api/chat`.

Antigravity should:
- Use the same `systemPrompt` and `MODEL` constants.
- Read `process.env.GEMINI_API_KEY` the same way.
- Return JSON `{ reply: string }` on success.

---

## Step 4 – Implement the Chatbot React Component

Antigravity must create a reusable **client‑side component** that:
- Maintains a list of messages with `role: "user" | "assistant"` and `content`.
- Sends the latest user message to `/api/chat` via `fetch`.
- Updates the UI with the assistant reply.
- Displays a loading state while waiting for the response.

### 4.1 – Component File `components/Chatbot.tsx`

Antigravity must create `components/Chatbot.tsx` with the following content:

```tsx
// components/Chatbot.tsx
"use client";

import React, { useState } from "react";

interface ChatMessage {
  role: "user" | "assistant";
  content: string;
}

const Chatbot: React.FC = () => {
  const [messages, setMessages] = useState<ChatMessage[]>([]);
  const [input, setInput] = useState("");
  const [loading, setLoading] = useState(false);

  const sendMessage = async () => {
    const trimmed = input.trim();
    if (!trimmed) return;

    const newMessages = [
      ...messages,
      { role: "user", content: trimmed } as ChatMessage,
    ];
    setMessages(newMessages);
    setInput("");
    setLoading(true);

    try {
      const res = await fetch("/api/chat", {
        method: "POST",
        headers: { "Content-Type": "application/json" },
        body: JSON.stringify({ message: trimmed }),
      });

      const data = await res.json();

      if (!res.ok) {
        throw new Error(data.error || "Request failed");
      }

      const assistantMessage: ChatMessage = {
        role: "assistant",
        content: data.reply,
      };

      setMessages([...newMessages, assistantMessage]);
    } catch (err: any) {
      console.error(err);
      const errorMessage: ChatMessage = {
        role: "assistant",
        content:
          "Sorry, something went wrong while contacting the Gemini API. Please try again.",
      };
      setMessages([...newMessages, errorMessage]);
    } finally {
      setLoading(false);
    }
  };

  const handleKeyDown = (
    e: React.KeyboardEvent<HTMLInputElement>
  ) => {
    if (e.key === "Enter" && !e.shiftKey) {
      e.preventDefault();
      if (!loading) sendMessage();
    }
  };

  return (
    <div className="fixed bottom-4 right-4 w-80 rounded-lg shadow-lg bg-white border flex flex-col">
      <div className="px-3 py-2 border-b bg-gray-100 font-semibold text-sm">
        AML Assistant (Gemini)
      </div>

      <div className="flex-1 p-3 h-64 overflow-y-auto text-sm space-y-2">
        {messages.length === 0 && (
          <div className="text-gray-500">
            Ask me anything about AML, graph analytics, or your dashboard.
          </div>
        )}
        {messages.map((m, idx) => (
          <div
            key={idx}
            className={`whitespace-pre-wrap ${
              m.role === "user"
                ? "text-right text-blue-700"
                : "text-left text-gray-800"
            }`}
          >
            <span className="font-semibold">
              {m.role === "user" ? "You: " : "Assistant: "}
            </span>
            {m.content}
          </div>
        ))}
        {loading && (
          <div className="text-gray-500 italic">Thinking…</div>
        )}
      </div>

      <div className="flex items-center gap-2 p-2 border-t bg-gray-50">
        <input
          className="flex-1 border rounded px-2 py-1 text-sm focus:outline-none focus:ring-1 focus:ring-blue-500"
          placeholder="Type your question..."
          value={input}
          onChange={(e) => setInput(e.target.value)}
          onKeyDown={handleKeyDown}
        />
        <button
          className="px-3 py-1 rounded bg-blue-600 text-white text-xs disabled:bg-gray-400"
          onClick={sendMessage}
          disabled={loading}
        >
          Send
        </button>
      </div>
    </div>
  );
};

export default Chatbot;
```

Antigravity may adjust CSS classes if Tailwind is not available, but the **component interface** and behavior must remain the same.

---

## Step 5 – Integrate the Chatbot into the Dashboard Page

Antigravity must integrate the `Chatbot` component into an existing dashboard page without breaking current functionality.

Assuming an App Router page at `app/dashboard/page.tsx`, Antigravity must:

1. Import the `Chatbot` component.
2. Render it once at the root of the page.

Example implementation:

```tsx
// app/dashboard/page.tsx
import Chatbot from "@/components/Chatbot";

export default function DashboardPage() {
  return (
    <div className="relative min-h-screen">
      {/* Existing AML dashboard content goes here */}

      {/* Gemini-powered AML assistant chatbot */}
      <Chatbot />
    </div>
  );
}
```

If the page path differs (e.g. `app/aml/page.tsx`), Antigravity must adapt the import path but keep the structure: the chatbot should be a fixed widget overlaying the main dashboard content.

---

## Step 6 – Behavioural Expectations for the Chatbot

Antigravity should ensure the chatbot behaves as follows:

- The first load shows a short hint prompt: "Ask me anything about AML, graph analytics, or your dashboard.".
- User messages appear right‑aligned and blue; assistant messages left‑aligned and gray (or equivalent styles).
- Pressing **Enter** in the input field sends the message.
- While waiting for Gemini, a "Thinking…" indicator is shown.
- Errors from the API are caught and displayed as a polite error message from the assistant.

Antigravity must not store messages anywhere except in component state; no backend persistence is required.

---

## Step 7 – Security and Key Management Rules

Antigravity must follow these security rules:

1. **Never expose `GEMINI_API_KEY` to client‑side code.**
   - Only server‑side files (API route) may read `process.env.GEMINI_API_KEY`.
2. **Do not log the API key.**
   - Logging errors from the Gemini client is allowed, but the key itself must never be printed.
3. **Avoid rate‑limit abuse.**
   - The chatbot is for moderate interactive use; Antigravity must not create background loops that spam the API.
4. **Keep the route simple.**
   - One user message → one Gemini call → one assistant reply.

---

## Step 8 – Testing Instructions

After Antigravity implements all changes, the human developer should:

1. Ensure `.env.local` contains a valid `GEMINI_API_KEY` from Google AI Studio.
2. Run the development server:

```bash
npm run dev
```

3. Open the AML dashboard page in a browser (e.g., `http://localhost:3000/dashboard`).
4. Use the chatbot widget:
   - Ask questions like "Explain how PageRank helps detect money laundering.".
   - Ask for guidance: "How do I interpret a high risk score on an account?".
5. Confirm:
   - The chatbot responds with AML‑related explanations.
   - No errors appear in the browser console or server logs during normal use.

If any error occurs, Antigravity should:
- Check that `GEMINI_API_KEY` is set.
- Verify that the `@google/genai` client is correctly imported and initialized.
- Ensure the API route path matches `/api/chat`.

---

## Step 9 – Extensibility Notes for Antigravity

Antigravity may optionally:

- Extend the request payload to include **context**, such as the currently selected account or risk score.
- Maintain a **short chat history** by sending previous messages in the `input` array of the Interactions API call.
- Add light UI enhancements (e.g. message timestamps), as long as the core API contract (`POST /api/chat` → `{ reply: string }`) stays unchanged.

Antigravity must keep the implementation **modular**:
- Chatbot logic stays in `components/Chatbot.tsx`.
- Gemini integration stays in `app/api/chat/route.ts` (or equivalent pages‑router file).

This ensures the chatbot can later be reused or extended without impacting core AML graph analytics logic.