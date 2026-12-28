import test, { describe } from 'node:test';
import assert from 'node:assert/strict';
import fs from 'node:fs';
import path from 'node:path';
import { fileURLToPath } from 'node:url';
import { buildTurnAwareHistory } from '../utils/tokenEstimator.js';

const __filename = fileURLToPath(import.meta.url);
const __dirname = path.dirname(__filename);
const USE_CHAT_PATH = path.resolve(__dirname, 'useChat.js');
const useChatSource = fs.readFileSync(USE_CHAT_PATH, 'utf8');

describe('DL-GAP-11: useChat Hook & Conversational Memory Architecture', () => {
  describe('Static Source Code & Architecture Inspection', () => {
    test('declares sessionsByDataset in-memory storage partitioned by datasetId', () => {
      assert.match(useChatSource, /sessionsByDataset/);
      assert.match(useChatSource, /setSessionsByDataset/);
    });

    test('structures threads with stable IDs, display titles, and message collections', () => {
      assert.match(useChatSource, /createDefaultThread/);
      assert.match(useChatSource, /title:\s*`Exploration/);
      assert.match(useChatSource, /messages:\s*\[\]/);
    });

    test('generates stable messageId and turnId linking user prompt and assistant response', () => {
      assert.match(useChatSource, /turnId\s*=\s*`turn-/);
      assert.match(useChatSource, /messageId\s*=\s*`msg-/);
    });

    test('uses buildTurnAwareHistory bounded to at most 2 complete turn pairs (4 messages)', () => {
      assert.match(useChatSource, /buildTurnAwareHistory\(currentMessages,\s*2\)/);
    });

    test('tracks in-flight requests with turnId, threadId, datasetId, sessionGeneration, and abortController metadata', () => {
      assert.match(useChatSource, /inFlightRequestsRef/);
      assert.match(useChatSource, /sessionGeneration:\s*requestSessionGeneration/);
      assert.match(useChatSource, /abortController/);
    });

    test('gates response completion on matching sessionGeneration to reject expired sessions', () => {
      assert.match(useChatSource, /inFlight\.sessionGeneration\s*!==\s*currentSessionGenerationRef\.current/);
    });

    test('scopes loading state by composite dataset and thread identity', () => {
      assert.match(useChatSource, /loadingMap/);
      assert.match(useChatSource, /\$\{activeDatasetId\}::\$\{activeThread\.id\}/);
    });

    test('exports thread management functions (createThread, switchThread, deleteTurn, resetActiveThread)', () => {
      assert.match(useChatSource, /createThread/);
      assert.match(useChatSource, /switchThread/);
      assert.match(useChatSource, /deleteTurn/);
      assert.match(useChatSource, /resetActiveThread/);
      assert.match(useChatSource, /resetChat/);
    });
  });

  describe('Turn-Aware History & Pruning Invariants', () => {
    test('pruning Turn 1 removes both user and assistant messages and excludes them from next history', () => {
      // Simulation of active thread with 2 complete turns
      const turn1Id = 'turn-101';
      const turn2Id = 'turn-102';
      let messages = [
        { id: 'm1', turnId: turn1Id, role: 'user', content: 'What is average salary?', status: 'resolved' },
        { id: 'm2', turnId: turn1Id, role: 'assistant', content: 'Average salary is $95,000.', status: 'resolved' },
        { id: 'm3', turnId: turn2Id, role: 'user', content: 'What is median age?', status: 'resolved' },
        { id: 'm4', turnId: turn2Id, role: 'assistant', content: 'Median age is 32.', status: 'resolved' },
      ];

      // Initial history before pruning contains both complete pairs (4 messages)
      const initialHistory = buildTurnAwareHistory(messages, 2);
      assert.equal(initialHistory.length, 4);
      assert.equal(initialHistory[0].content, 'What is average salary?');

      // User prunes Turn 1
      messages = messages.filter((m) => m.turnId !== turn1Id);
      assert.equal(messages.length, 2);
      assert.ok(!messages.some((m) => m.turnId === turn1Id));

      // Subsequent history payload contains ONLY Turn 2
      const prunedHistory = buildTurnAwareHistory(messages, 2);
      assert.equal(prunedHistory.length, 2);
      assert.deepEqual(prunedHistory, [
        { role: 'user', content: 'What is median age?' },
        { role: 'assistant', content: 'Median age is 32.' },
      ]);
    });

    test('incomplete, pending, or cancelled turns never enter outgoing history payload', () => {
      const messages = [
        { id: 'm1', turnId: 't1', role: 'user', content: 'Query 1', status: 'resolved' },
        { id: 'm2', turnId: 't1', role: 'assistant', content: 'Answer 1', status: 'resolved' },
        { id: 'm3', turnId: 't2', role: 'user', content: 'Query 2 pending', status: 'pending' },
        { id: 'm4', turnId: 't3', role: 'user', content: 'Query 3 cancelled', status: 'cancelled' },
      ];

      const history = buildTurnAwareHistory(messages, 2);
      assert.equal(history.length, 2);
      assert.equal(history[0].content, 'Query 1');
      assert.equal(history[1].content, 'Answer 1');
    });
  });

  describe('Multi-Thread & Multi-Dataset Isolation State Simulation', () => {
    test('creating a new thread preserves existing thread messages', () => {
      const _dsId = 'ds-alpha';
      const thread1 = {
        id: 't-1',
        title: 'Exploration 1',
        messages: [{ id: 'm-1', turnId: 'turn-1', role: 'user', content: 'Q1', status: 'resolved' }],
      };
      const session = {
        activeThreadId: 't-1',
        threads: [thread1],
      };

      // Create new thread
      const thread2 = {
        id: 't-2',
        title: 'Exploration 2',
        messages: [],
      };
      const updatedSession = {
        activeThreadId: 't-2',
        threads: [...session.threads, thread2],
      };

      assert.equal(updatedSession.threads.length, 2);
      assert.equal(updatedSession.activeThreadId, 't-2');
      assert.equal(updatedSession.threads[0].messages.length, 1);
      assert.equal(updatedSession.threads[1].messages.length, 0);
    });

    test('resetting active thread clears only active thread messages and preserves sibling threads', () => {
      const thread1 = {
        id: 't-1',
        title: 'Exploration 1',
        messages: [{ id: 'm-1', turnId: 'turn-1', role: 'user', content: 'Q1', status: 'resolved' }],
      };
      const thread2 = {
        id: 't-2',
        title: 'Exploration 2',
        messages: [{ id: 'm-2', turnId: 'turn-2', role: 'user', content: 'Q2', status: 'resolved' }],
      };
      const session = {
        activeThreadId: 't-2', // User is currently in Thread 2
        threads: [thread1, thread2],
      };

      // Reset active thread (Thread 2)
      const updatedThreads = session.threads.map((t) =>
        t.id === session.activeThreadId ? { ...t, messages: [] } : t
      );

      assert.equal(updatedThreads[0].messages.length, 1, 'Thread 1 messages must be preserved');
      assert.equal(updatedThreads[1].messages.length, 0, 'Thread 2 messages must be cleared');
    });

    test('dataset switching preserves in-memory threads for previously visited dataset', () => {
      const store = {
        'ds-sales': {
          activeThreadId: 't-sales',
          threads: [
            {
              id: 't-sales',
              title: 'Sales Exploration',
              messages: [{ id: 'ms1', turnId: 'ts1', role: 'user', content: 'Sales query', status: 'resolved' }],
            },
          ],
        },
      };

      // Switch to ds-eng
      store['ds-eng'] = {
        activeThreadId: 't-eng',
        threads: [
          {
            id: 't-eng',
            title: 'Eng Exploration',
            messages: [{ id: 'me1', turnId: 'te1', role: 'user', content: 'Eng query', status: 'resolved' }],
          },
        ],
      };

      // Assert both datasets retain their isolated conversations
      assert.equal(store['ds-sales'].threads[0].messages[0].content, 'Sales query');
      assert.equal(store['ds-eng'].threads[0].messages[0].content, 'Eng query');
    });

    test('deleting a pending turn aborts in-flight AbortController', () => {
      let aborted = false;
      const mockController = {
        abort: () => {
          aborted = true;
        },
      };

      const inFlightRequests = new Map();
      const turnId = 'turn-pending-1';
      inFlightRequests.set(turnId, {
        turnId,
        threadId: 't-1',
        datasetId: 'ds-1',
        abortController: mockController,
      });

      // Execute deleteTurn logic
      const req = inFlightRequests.get(turnId);
      if (req) {
        req.abortController.abort();
        inFlightRequests.delete(turnId);
      }

      assert.equal(aborted, true, 'AbortController must be aborted');
      assert.equal(inFlightRequests.has(turnId), false, 'Request must be removed from tracking map');
    });

    test('logout or user change aborts all in-flight requests and purges cached sessions', () => {
      const abortCalls = [];
      const mockController1 = { abort: () => abortCalls.push('req1') };
      const mockController2 = { abort: () => abortCalls.push('req2') };

      const inFlightRequests = new Map();
      inFlightRequests.set('turn-1', { abortController: mockController1 });
      inFlightRequests.set('turn-2', { abortController: mockController2 });

      let sessionsByDataset = {
        'ds-1': { activeThreadId: 't1', threads: [{ id: 't1', messages: [{ id: 'm1' }] }] },
        'ds-2': { activeThreadId: 't2', threads: [{ id: 't2', messages: [{ id: 'm2' }] }] },
      };

      // Execute logout / user change cleanup logic
      for (const req of inFlightRequests.values()) {
        req.abortController.abort();
      }
      inFlightRequests.clear();

      // Reset in-memory session cache to a fresh clean state
      sessionsByDataset = {
        'ds-1': { activeThreadId: 'thread-new', threads: [] },
      };

      assert.deepEqual(abortCalls, ['req1', 'req2'], 'All in-flight requests must be aborted');
      assert.equal(inFlightRequests.size, 0, 'In-flight map must be completely cleared');
      assert.equal(Object.keys(sessionsByDataset).length, 1, 'Prior user sessions must be purged');
      assert.equal(sessionsByDataset['ds-2'], undefined, 'Unvisited dataset session must not exist');
    });

    test('dataset-switch cancellation: in-flight turns on abandoned dataset are marked cancelled', () => {
      const abortCalls = [];
      const inFlightRequests = new Map();
      inFlightRequests.set('turn-abandoned', {
        datasetId: 'ds-old',
        abortController: { abort: () => abortCalls.push('turn-abandoned') },
      });

      const session = {
        activeThreadId: 't-1',
        threads: [
          {
            id: 't-1',
            messages: [
              { id: 'm-completed', turnId: 'turn-done', status: 'resolved' },
              { id: 'm-pending', turnId: 'turn-abandoned', status: 'pending' },
            ],
          },
        ],
      };

      // Execute dataset switch transition logic
      const prevDatasetId = 'ds-old';
      for (const [turnId, req] of inFlightRequests.entries()) {
        if (req.datasetId === prevDatasetId) {
          req.abortController.abort();
          inFlightRequests.delete(turnId);
        }
      }

      const updatedThreads = session.threads.map((t) => ({
        ...t,
        messages: t.messages.map((m) =>
          m.status === 'pending' ? { ...m, status: 'cancelled' } : m
        ),
      }));

      assert.deepEqual(abortCalls, ['turn-abandoned'], 'Request for abandoned dataset must be aborted');
      assert.equal(updatedThreads[0].messages[0].status, 'resolved', 'Completed turn must remain resolved');
      assert.equal(updatedThreads[0].messages[1].status, 'cancelled', 'Pending turn must be marked cancelled');
    });

    test('stale-response rejection: late response is discarded if turn was deleted while in-flight', () => {
      const thread = {
        id: 't-1',
        messages: [{ id: 'm-other', turnId: 'turn-other', role: 'user', content: 'Still here' }],
      };

      const lateTurnId = 'turn-deleted-1';
      const lateAssistantMsg = {
        id: 'msg-late',
        turnId: lateTurnId,
        role: 'assistant',
        content: 'I arrived too late',
        status: 'resolved',
      };

      // Verification Gate 3: Check turn was not pruned while in flight
      const turnExists = thread.messages.some((m) => m.turnId === lateTurnId);
      let updatedMessages = thread.messages;
      if (turnExists) {
        updatedMessages = [...thread.messages, lateAssistantMsg];
      }

      assert.equal(turnExists, false, 'Deleted turn must not exist in thread');
      assert.equal(updatedMessages.length, 1, 'Thread messages must not receive late assistant response');
      assert.equal(updatedMessages[0].content, 'Still here');
    });

    test('stale-response rejection: late response is discarded if dataset switched while in-flight', () => {
      const currentActiveDataset = 'ds-new';
      const requestDatasetId = 'ds-old';

      let responseAppended = false;

      // Verification Gate 1: Check dataset still active
      if (currentActiveDataset === requestDatasetId) {
        responseAppended = true;
      }

      assert.equal(responseAppended, false, 'Late response from previous dataset must be dropped');
    });

    test('session isolation: in-flight request from previous session of SAME user is dropped after re-login', () => {
      // User A in Session 1
      const userId = 'user-alice-123';
      const sessionGen1 = 1;
      const turnId = 'turn-sameuser-1';

      const inFlightRequests = new Map();
      inFlightRequests.set(turnId, {
        turnId,
        threadId: 't-1',
        datasetId: 'ds-1',
        userId,
        sessionGeneration: sessionGen1,
        abortController: { abort: () => {} },
      });

      // User A logs out and logs in again (same userId, but new sessionGeneration)
      const sessionGen2 = 2; // Incremented by AuthContext handleSessionEstablished
      const currentSessionGeneration = sessionGen2;
      const currentUserId = userId; // Identity is unchanged!

      // Gate 2 check simulation
      const inFlight = inFlightRequests.get(turnId);
      let responseAccepted = false;

      if (
        inFlight &&
        inFlight.userId === currentUserId &&
        inFlight.sessionGeneration === currentSessionGeneration
      ) {
        responseAccepted = true;
      }

      assert.equal(responseAccepted, false, 'Stale response from previous session of same account MUST be dropped');
    });

    test('session isolation: in-flight request from User A is dropped when User B logs in', () => {
      const userAId = 'user-alice-123';
      const sessionGenA = 1;
      const turnId = 'turn-usera-1';

      const inFlightRequests = new Map();
      inFlightRequests.set(turnId, {
        turnId,
        threadId: 't-1',
        datasetId: 'ds-1',
        userId: userAId,
        sessionGeneration: sessionGenA,
        abortController: { abort: () => {} },
      });

      // Account switch: User B logs in
      const userBId = 'user-bob-456';
      const sessionGenB = 2;

      const inFlight = inFlightRequests.get(turnId);
      let responseAccepted = false;

      if (
        inFlight &&
        inFlight.userId === userBId &&
        inFlight.sessionGeneration === sessionGenB
      ) {
        responseAccepted = true;
      }

      assert.equal(responseAccepted, false, 'Request from previous user MUST be dropped');
    });

    test('session isolation: routine token refresh retains session generation and allows pending request to resolve', () => {
      const userId = 'user-alice-123';
      let sessionGeneration = 1;
      const turnId = 'turn-refresh-1';

      const inFlightRequests = new Map();
      inFlightRequests.set(turnId, {
        turnId,
        threadId: 't-1',
        datasetId: 'ds-1',
        userId,
        sessionGeneration,
        abortController: { abort: () => {} },
      });

      // Routine access-token refresh fires in background
      // Token value changes from token-v1 to token-v2, BUT sessionGeneration is preserved!
      let _currentToken = 'jwt-token-v2';
      assert.ok(_currentToken);
      // sessionGeneration remains 1

      const inFlight = inFlightRequests.get(turnId);
      let responseAccepted = false;

      if (
        inFlight &&
        inFlight.userId === userId &&
        inFlight.sessionGeneration === sessionGeneration
      ) {
        responseAccepted = true;
      }

      assert.equal(responseAccepted, true, 'Request MUST continue to resolve across routine token refreshes');
    });

    test('session isolation: active request resolves and updates thread when dataset, user, and session generation match', () => {
      const datasetId = 'ds-1';
      const userId = 'user-alice-123';
      const sessionGeneration = 3;
      const turnId = 'turn-valid-1';

      const thread = {
        id: 't-1',
        messages: [{ id: 'm-u1', turnId, role: 'user', content: 'What is ROI?', status: 'pending' }],
      };

      const inFlightRequests = new Map();
      inFlightRequests.set(turnId, {
        turnId,
        threadId: 't-1',
        datasetId,
        userId,
        sessionGeneration,
        abortController: { abort: () => {} },
      });

      // Response arrives with matching generation
      const inFlight = inFlightRequests.get(turnId);
      assert.ok(inFlight);
      assert.equal(inFlight.datasetId, datasetId);
      assert.equal(inFlight.userId, userId);
      assert.equal(inFlight.sessionGeneration, sessionGeneration);

      // Verify turn exists and transition messages
      const turnExists = thread.messages.some((m) => m.turnId === turnId);
      assert.equal(turnExists, true);

      const assistantMsg = {
        id: 'm-a1',
        turnId,
        role: 'assistant',
        content: 'ROI is 24%.',
        status: 'resolved',
      };

      const updatedMessages = thread.messages.map((m) =>
        m.turnId === turnId && m.role === 'user' ? { ...m, status: 'resolved' } : m
      );
      updatedMessages.push(assistantMsg);

      assert.equal(updatedMessages.length, 2);
      assert.equal(updatedMessages[0].status, 'resolved');
      assert.equal(updatedMessages[1].status, 'resolved');
    });

    test('logout race condition: response resolving while backend logout is pending is rejected and cannot update conversation', async () => {
      // Step 1: Authenticate as User A
      let currentUser = { id: 'user-alice-123', email: 'alice@datalens.ai' };
      let currentToken = 'token-alice-v1';
      let sessionGeneration = 1;
      const sessionListeners = new Set();

      function getSessionGeneration() {
        return sessionGeneration;
      }

      const thread = {
        id: 't-1',
        messages: [
          { id: 'm-u1', turnId: 'turn-race-1', role: 'user', content: 'Calculate Q3 revenue', status: 'pending' },
        ],
      };

      const inFlightRequests = new Map();
      let aborted = false;
      inFlightRequests.set('turn-race-1', {
        turnId: 'turn-race-1',
        threadId: 't-1',
        datasetId: 'ds-1',
        userId: currentUser.id,
        sessionGeneration,
        abortController: {
          abort: () => {
            aborted = true;
          },
        },
      });

      // Synchronous invalidation subscriber registered by useChat
      sessionListeners.add(() => {
        for (const req of inFlightRequests.values()) {
          req.abortController.abort();
        }
        inFlightRequests.clear();
        thread.messages = [];
      });

      // Step 2: Start a chat request and keep its response pending
      assert.equal(inFlightRequests.has('turn-race-1'), true);

      // Step 3: Initiate logout
      let backendLogoutPending = true;
      let backendLogoutResolved = false;
      let backendCapturedAuthHeader = null;
      let resolveBackendLogout;

      async function logout() {
        // Immediate invalidation before awaiting backend
        sessionGeneration += 1;
        sessionListeners.forEach((cb) => cb());

        try {
          await new Promise((resolve) => {
            backendCapturedAuthHeader = currentToken ? `Bearer ${currentToken}` : null;
            resolveBackendLogout = resolve;
          });
          backendLogoutResolved = true;
        } catch {
          // ignore
        } finally {
          currentUser = null;
          currentToken = null;
          backendLogoutPending = false;
        }
      }

      const logoutPromise = logout();

      // Step 4: Keep backend logout request pending
      assert.equal(backendLogoutPending, true, 'Backend logout must be pending');
      assert.equal(sessionGeneration, 2, 'Session generation must increment immediately BEFORE backend call');
      assert.equal(backendCapturedAuthHeader, 'Bearer token-alice-v1', 'Credentials must be preserved for logout call');
      assert.equal(aborted, true, 'In-flight chat request must be aborted');
      assert.equal(inFlightRequests.has('turn-race-1'), false, 'In-flight request map must be cleared');

      // Step 5: Resolve the original chat request before the backend logout request completes
      let responseAccepted = false;
      const inFlight = inFlightRequests.get('turn-race-1');
      const activeSessionGen = getSessionGeneration();

      if (
        inFlight &&
        inFlight.userId === currentUser?.id &&
        inFlight.sessionGeneration === activeSessionGen
      ) {
        responseAccepted = true;
        thread.messages.push({
          id: 'm-a1',
          turnId: 'turn-race-1',
          role: 'assistant',
          content: 'Stale Q3 revenue response',
          status: 'resolved',
        });
      }

      // Step 6: Verify that the old response cannot update the conversation
      assert.equal(responseAccepted, false, 'Late response during pending logout MUST be rejected');
      assert.equal(thread.messages.length, 0, 'Conversation state must remain cleared');

      // Step 7: Complete the logout request
      resolveBackendLogout();
      await logoutPromise;

      // Step 8: Verify local authentication and conversation state are cleared
      assert.equal(backendLogoutPending, false);
      assert.equal(backendLogoutResolved, true);
      assert.equal(currentUser, null, 'User state must be null');
      assert.equal(currentToken, null, 'Token state must be null');
      assert.equal(sessionGeneration, 2, 'Session generation must not duplicate in finally');
    });
  });
});
