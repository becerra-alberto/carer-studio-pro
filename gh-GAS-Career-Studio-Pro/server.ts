import express from 'express';
import { createServer as createViteServer } from 'vite';
import path from 'path';
import { fileURLToPath } from 'url';

const __dirname = path.dirname(fileURLToPath(import.meta.url));

// --- Fixture Data ---

const POPULATED_DATA = {
  dashboard: {
    applications_by_status: {
      captured: 3,
      drafted: 2,
      applied: 5,
      interviewing: 1,
      rejected: 2,
      offer: 0
    },
    last_application_at: "2026-02-24T14:32:00+00:00",
    this_week_count: 4,
    this_month_count: 9,
    avg_lint_score: 0.84,
    intermediate_state_applications: [
      {
        application_id: "a1b2c3d4-e5f6-7890-abcd-ef1234567890",
        company: "Stripe",
        job_title: "Senior Backend Engineer",
        status: "captured",
        reason: "captured 2h ago"
      },
      {
        application_id: "b2c3d4e5-f6a7-8901-bcde-f12345678901",
        company: "Anthropic",
        job_title: "Staff Engineer",
        status: "drafted",
        reason: "drafted 5d ago"
      },
      {
        application_id: "c3d4e5f6-a7b8-9012-cdef-123456789012",
        company: "Figma",
        job_title: "Design Engineer",
        status: "interviewing",
        reason: "interviewing 3d ago"
      }
    ]
  },
  search_results: {
    results: [
      {
        application_id: "a1b2c3d4-e5f6-7890-abcd-ef1234567890",
        company: "Stripe",
        job_title: "Senior Backend Engineer",
        status: "captured",
        captured_at: "2026-02-24T14:32:00+00:00",
        lint_score: null
      },
      {
        application_id: "d4e5f6a7-b8c9-0123-defa-234567890123",
        company: "Vercel",
        job_title: "Staff Software Engineer",
        status: "applied",
        captured_at: "2026-02-22T09:15:00+00:00",
        lint_score: 0.91
      },
      {
        application_id: "e5f6a7b8-c9d0-1234-efab-345678901234",
        company: "Anthropic",
        job_title: "Senior ML Engineer",
        status: "interviewing",
        captured_at: "2026-02-18T11:45:00+00:00",
        lint_score: 0.87
      },
      {
        application_id: "f6a7b8c9-d0e1-2345-fabc-456789012345",
        company: "Figma",
        job_title: "Product Designer",
        status: "applied",
        captured_at: "2026-02-20T16:20:00+00:00",
        lint_score: 0.79
      },
      {
        application_id: "b2c3d4e5-f6a7-8901-bcde-f12345678901",
        company: "Notion",
        job_title: "Staff Product Manager",
        status: "drafted",
        captured_at: "2026-02-21T08:30:00+00:00",
        lint_score: 0.82
      },
      {
        application_id: "17a8b9c0-d1e2-3456-abcd-567890123456",
        company: "Datadog",
        job_title: "Senior Site Reliability Engineer",
        status: "applied",
        captured_at: "2026-02-15T13:00:00+00:00",
        lint_score: 0.88
      },
      {
        application_id: "28b9c0d1-e2f3-4567-bcde-678901234567",
        company: "Supabase",
        job_title: "Backend Engineer",
        status: "rejected",
        captured_at: "2026-02-10T10:00:00+00:00",
        lint_score: 0.73
      }
    ],
    total: 7
  },
  atoms_health: {
    last_ingestion_date: "2026-02-20T09:00:00+00:00",
    last_updated_date: "2026-02-23T15:30:00+00:00",
    recency_buckets: {
      "<6mo": 28,
      "6-18mo": 12,
      "18-36mo": 5,
      "3+yr": 2
    },
    pending_count: 3,
    unquantified_count: 7,
    zero_selection_count: 4,
    retired_count: 6,
    coverage_gaps: [
      {
        role_id: "r-001",
        company: "Early Career Co",
        title: "Junior Developer"
      }
    ]
  },
  server_status: {
    status: "ok",
    db_connected: true,
    migrations_applied: 16,
    uptime_seconds: 3842.51
  }
};

const EMPTY_DATA = {
  dashboard: {
    applications_by_status: {
      captured: 0,
      drafted: 0,
      applied: 0,
      interviewing: 0,
      rejected: 0,
      offer: 0
    },
    last_application_at: null,
    this_week_count: 0,
    this_month_count: 0,
    avg_lint_score: null,
    intermediate_state_applications: []
  },
  search_results: {
    results: [],
    total: 0
  },
  atoms_health: {
    last_ingestion_date: null,
    last_updated_date: null,
    recency_buckets: {
      "<6mo": 0,
      "6-18mo": 0,
      "18-36mo": 0,
      "3+yr": 0
    },
    pending_count: 0,
    unquantified_count: 0,
    zero_selection_count: 0,
    retired_count: 0,
    coverage_gaps: []
  },
  server_status: {
    status: "ok",
    db_connected: true,
    migrations_applied: 16,
    uptime_seconds: 12.30
  }
};

async function startServer() {
  const app = express();
  const PORT = 3000;

  app.use(express.json());

  // Helper to choose data source
  const getData = (req: express.Request) => {
    return req.query.empty === 'true' ? EMPTY_DATA : POPULATED_DATA;
  };

  // --- API Routes (v1) ---

  // GET /api/v1/status
  app.get('/api/v1/status', (req, res) => {
    const data = getData(req);
    // Simulate uptime increasing
    const status = { ...data.server_status };
    if (req.query.empty !== 'true') {
        status.uptime_seconds += process.uptime(); 
    }
    res.json(status);
  });

  // GET /api/v1/dashboard
  app.get('/api/v1/dashboard', (req, res) => {
    res.json(getData(req).dashboard);
  });

  // GET /api/v1/applications/search
  app.get('/api/v1/applications/search', (req, res) => {
    const data = getData(req);
    const { query, status } = req.query;
    
    let results = [...data.search_results.results];

    if (query) {
      const q = (query as string).toLowerCase();
      results = results.filter(r => 
        r.company.toLowerCase().includes(q) || 
        r.job_title.toLowerCase().includes(q)
      );
    }

    if (status && status !== 'All') {
       results = results.filter(r => r.status.toLowerCase() === (status as string).toLowerCase());
    }

    res.json({
        results,
        total: results.length
    });
  });

  // GET /api/v1/atoms/health
  app.get('/api/v1/atoms/health', (req, res) => {
    res.json(getData(req).atoms_health);
  });

  // SSE Endpoint
  app.get('/api/v1/events/stream', (req, res) => {
    res.setHeader('Content-Type', 'text/event-stream');
    res.setHeader('Cache-Control', 'no-cache');
    res.setHeader('Connection', 'keep-alive');
    res.flushHeaders();

    const sendEvent = (type: string, data: any) => {
      res.write(`event: ${type}\n`);
      res.write(`data: ${JSON.stringify(data)}\n\n`);
    };

    sendEvent('connected', { time: new Date().toISOString() });

    const interval = setInterval(() => {
      sendEvent('ping', { time: new Date().toISOString() });
    }, 15000);

    req.on('close', () => {
      clearInterval(interval);
      res.end();
    });
  });

  // Vite middleware for development
  if (process.env.NODE_ENV !== 'production') {
    const vite = await createViteServer({
      server: { middlewareMode: true },
      appType: 'spa',
    });
    app.use(vite.middlewares);
  } else {
    app.use(express.static(path.resolve(__dirname, 'dist')));
    app.get('*', (req, res) => {
      res.sendFile(path.resolve(__dirname, 'dist', 'index.html'));
    });
  }

  app.listen(PORT, '0.0.0.0', () => {
    console.log(`Server running on http://localhost:${PORT}`);
  });
}

startServer();
