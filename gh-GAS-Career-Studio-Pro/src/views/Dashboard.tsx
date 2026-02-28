import React, { useEffect, useState } from 'react';
import { 
  Search, 
  AlertCircle, 
  ArrowRight, 
  TrendingUp, 
  Briefcase,
  Activity,
  Database,
  RefreshCw,
  Plus,
  CheckCircle2,
  AlertTriangle,
  Loader2,
  X
} from 'lucide-react';
import { LineChart, Line, XAxis, YAxis, CartesianGrid, Tooltip, ResponsiveContainer, BarChart, Bar, Cell } from 'recharts';
import { formatDistanceToNow } from 'date-fns';
import { useEventStream } from '../hooks/useEventStream';
import { cn } from '../lib/utils';
import { motion, AnimatePresence } from 'motion/react';
import { DashboardData, SearchResponse, AtomsHealth } from '../types';
import { CountUp } from '../components/CountUp';
import { useNavigate } from 'react-router-dom';

export default function Dashboard() {
  const [dashboardData, setDashboardData] = useState<DashboardData | null>(null);
  const [searchData, setSearchData] = useState<SearchResponse | null>(null);
  const [atomsData, setAtomsData] = useState<AtomsHealth | null>(null);
  const [isLoading, setIsLoading] = useState(true);
  const [error, setError] = useState(false);
  const [searchQuery, setSearchQuery] = useState('');
  const [roleFilter, setRoleFilter] = useState('');
  const [statusFilter, setStatusFilter] = useState('All');
  const [dateFilter, setDateFilter] = useState('');
  const { lastEvent } = useEventStream();
  const navigate = useNavigate();

  // Interactivity State
  const [isRefreshing, setIsRefreshing] = useState(false);
  const [isCaptureModalOpen, setIsCaptureModalOpen] = useState(false);
  const [captureForm, setCaptureForm] = useState({ company: '', title: '', location: '', description: '', url: '' });
  const [captureStatus, setCaptureStatus] = useState<'idle' | 'loading' | 'success'>('idle');
  const [captureAttempted, setCaptureAttempted] = useState(false);
  const [newCaptures, setNewCaptures] = useState<any[]>([]);

  // Needs Attention State
  const [analyzingIds, setAnalyzingIds] = useState<Set<string>>(new Set());
  const [analyzedIds, setAnalyzedIds] = useState<Set<string>>(new Set());
  const [updatingIds, setUpdatingIds] = useState<Set<string>>(new Set());
  const [updatedIds, setUpdatedIds] = useState<Set<string>>(new Set());
  const [hiddenAttentionIds, setHiddenAttentionIds] = useState<Set<string>>(new Set());
  const [openDropdownId, setOpenDropdownId] = useState<string | null>(null);
  const [toastMessage, setToastMessage] = useState<{ company: string, id: string } | null>(null);

  const fetchData = async () => {
    try {
      // Check for empty state toggle in URL (for testing)
      const urlParams = new URLSearchParams(window.location.search);
      const empty = urlParams.get('empty');
      const baseQuery = empty ? '?empty=true' : '';
      const searchSeparator = baseQuery ? '&' : '?';

      const [dashRes, searchRes, atomsRes] = await Promise.all([
        fetch(`/api/v1/dashboard${baseQuery}`),
        fetch(`/api/v1/applications/search${baseQuery}`),
        fetch(`/api/v1/atoms/health${baseQuery}`)
      ]);

      if (!dashRes.ok || !searchRes.ok || !atomsRes.ok) throw new Error('Failed to fetch');

      setDashboardData(await dashRes.json());
      setSearchData(await searchRes.json());
      setAtomsData(await atomsRes.json());
      setError(false);
    } catch (e) {
      setError(true);
    } finally {
      // Simulate skeleton delay
      setTimeout(() => setIsLoading(false), 500);
    }
  };

  useEffect(() => {
    fetchData();
  }, [lastEvent]);

  const handleRefresh = () => {
    setIsRefreshing(true);
    setTimeout(() => {
      fetchData();
      setIsRefreshing(false);
    }, 1000);
  };

  const handleAnalyze = (id: string, company: string) => {
    setAnalyzingIds(prev => new Set(prev).add(id));
    setTimeout(() => {
      setAnalyzingIds(prev => { const next = new Set(prev); next.delete(id); return next; });
      setAnalyzedIds(prev => new Set(prev).add(id));
      setTimeout(() => {
        setHiddenAttentionIds(prev => new Set(prev).add(id));
        setToastMessage({ company, id });
        setTimeout(() => setToastMessage(null), 4000);
      }, 500);
    }, 2500);
  };

  const handleUpdateStatus = (id: string, newStatus: string) => {
    setOpenDropdownId(null);
    setUpdatingIds(prev => new Set(prev).add(id));
    setUpdatingIds(prev => { const next = new Set(prev); next.delete(id); return next; });
    setUpdatedIds(prev => new Set(prev).add(id));
    setTimeout(() => {
      setHiddenAttentionIds(prev => new Set(prev).add(id));
    }, 1000);
  };

  const handleCaptureSubmit = (e: React.FormEvent) => {
    e.preventDefault();
    setCaptureAttempted(true);
    if (!captureForm.company || !captureForm.title) return;

    setCaptureStatus('loading');
    setTimeout(() => {
      setCaptureStatus('success');
      setTimeout(() => {
        setNewCaptures(prev => [{
          application_id: `new-${Date.now()}`,
          company: captureForm.company,
          job_title: captureForm.title,
          status: 'captured',
          captured_at: new Date().toISOString(),
          lint_score: null
        }, ...prev]);
        setIsCaptureModalOpen(false);
        setCaptureStatus('idle');
        setCaptureForm({ company: '', title: '', location: '', description: '', url: '' });
        setCaptureAttempted(false);
      }, 1000);
    }, 1000);
  };

  // Client-side filtering
  const filteredResults = [...newCaptures, ...(searchData?.results || [])].filter(app => {
    if (searchQuery && !app.company.toLowerCase().includes(searchQuery.toLowerCase())) return false;
    if (roleFilter && !app.job_title.toLowerCase().includes(roleFilter.toLowerCase())) return false;
    if (statusFilter !== 'All' && app.status.toLowerCase() !== statusFilter.toLowerCase()) return false;
    if (dateFilter && new Date(app.captured_at) < new Date(dateFilter)) return false;
    return true;
  });

  const visibleAttentionItems = dashboardData?.intermediate_state_applications.filter(app => !hiddenAttentionIds.has(app.application_id)) || [];

  // Animation variants
  const containerVariants = {
    hidden: { opacity: 0 },
    visible: { 
      opacity: 1,
      transition: { staggerChildren: 0.1 }
    },
    exit: { opacity: 0 }
  };

  const itemVariants = {
    hidden: { opacity: 0, y: 10 },
    visible: { opacity: 1, y: 0 }
  };

  // Mock data for charts (since fixture doesn't have historical run data yet)
  const lintTrendData = [
    { name: 'Run 1', score: 0.72 },
    { name: 'Run 2', score: 0.75 },
    { name: 'Run 3', score: 0.74 },
    { name: 'Run 4', score: 0.78 },
    { name: 'Run 5', score: 0.81 },
    { name: 'Run 6', score: 0.80 },
    { name: 'Run 7', score: 0.85 },
    { name: 'Run 8', score: 0.82 },
    { name: 'Run 9', score: 0.88 },
    { name: 'Run 10', score: 0.91 },
  ];

  const statusDistributionData = dashboardData ? [
    { name: 'Captured', count: dashboardData.applications_by_status.captured, color: '#9ca3af' },
    { name: 'Drafted', count: dashboardData.applications_by_status.drafted, color: '#60a5fa' },
    { name: 'Applied', count: dashboardData.applications_by_status.applied, color: '#4ade80' },
    { name: 'Interviewing', count: dashboardData.applications_by_status.interviewing, color: '#c084fc' },
    { name: 'Rejected', count: dashboardData.applications_by_status.rejected, color: '#f87171' },
    { name: 'Offer', count: dashboardData.applications_by_status.offer, color: '#fbbf24' },
  ].filter(d => d.count > 0).sort((a, b) => b.count - a.count) : [];

  // Loading State
  if (isLoading || isRefreshing) {
    return (
      <div className="p-8 max-w-7xl mx-auto space-y-8">
        <div className="flex justify-between items-center">
          <div className="h-8 w-32 bg-gray-200 rounded animate-pulse" />
          <div className="flex gap-2">
            <div className="h-9 w-24 bg-gray-200 rounded animate-pulse" />
            <div className="h-9 w-24 bg-gray-200 rounded animate-pulse" />
          </div>
        </div>
        <div className="grid grid-cols-1 md:grid-cols-4 gap-6">
          {[1, 2, 3, 4].map(i => (
            <div key={i} className="h-32 bg-gray-100 rounded-lg animate-pulse" />
          ))}
        </div>
        <div className="h-24 bg-gray-100 rounded-lg animate-pulse" />
        <div className="h-64 bg-gray-100 rounded-lg animate-pulse" />
        <div className="grid grid-cols-2 gap-8">
          <div className="h-64 bg-gray-100 rounded-lg animate-pulse" />
          <div className="h-64 bg-gray-100 rounded-lg animate-pulse" />
        </div>
      </div>
    );
  }

  // Error State
  if (error) {
    return (
      <div className="p-8 flex flex-col items-center justify-center h-full text-center">
        <AlertTriangle className="w-12 h-12 text-amber-500 mb-4" />
        <h2 className="text-xl font-semibold text-gray-900 mb-2">Unable to connect to server</h2>
        <p className="text-gray-500 mb-6">Is the backend running?</p>
        <button 
          onClick={fetchData}
          className="px-4 py-2 bg-blue-500 text-white rounded-md hover:bg-blue-600 transition-colors"
        >
          Retry
        </button>
      </div>
    );
  }

  // Empty State Logic
  const isEmpty = dashboardData?.applications_by_status.captured === 0 && 
                  dashboardData?.applications_by_status.drafted === 0 && 
                  dashboardData?.applications_by_status.applied === 0;

  return (
    <motion.div 
      initial="hidden"
      animate="visible"
      exit="exit"
      variants={containerVariants}
      className="p-8 max-w-7xl mx-auto space-y-8"
    >
      {/* Header */}
      <div className="flex items-center justify-between">
        <h1 className="text-2xl font-semibold text-gray-900">Dashboard</h1>
        <div className="flex items-center gap-3">
          <button 
            onClick={handleRefresh}
            className="p-2 text-gray-500 hover:text-gray-900 hover:bg-gray-100 rounded-md transition-colors"
            title="Refresh"
          >
            <RefreshCw className="w-4 h-4" />
          </button>
          <button 
            onClick={() => setIsCaptureModalOpen(true)}
            className="flex items-center gap-2 px-4 py-2 bg-white border border-gray-200 text-gray-700 font-medium rounded-md hover:bg-gray-50 transition-colors shadow-sm"
          >
            <Plus className="w-4 h-4" /> Capture
          </button>
        </div>
      </div>

      {/* Summary Cards */}
      <div className="grid grid-cols-1 md:grid-cols-2 lg:grid-cols-4 gap-6">
        {/* Total Applications */}
        <motion.div variants={itemVariants} className="bg-gray-50 p-6 rounded-lg border border-gray-200 hover:shadow-md transition-shadow">
          <div className="flex justify-between items-start mb-4">
            <h3 className="text-sm font-medium text-gray-500">Total Applications</h3>
            <Briefcase className="w-5 h-5 text-gray-400" />
          </div>
          <div className="text-3xl font-semibold text-gray-900 tracking-tight">
            <CountUp value={Object.values(dashboardData?.applications_by_status || {}).reduce((a: number, b: number) => a + b, 0) as number} />
          </div>
          <div className="text-xs text-gray-500 mt-1">
            +{dashboardData?.this_month_count} this month
          </div>
        </motion.div>

        {/* Active Pipeline */}
        <motion.div variants={itemVariants} className="bg-gray-50 p-6 rounded-lg border border-gray-200 hover:shadow-md transition-shadow">
          <div className="flex justify-between items-start mb-4">
            <h3 className="text-sm font-medium text-gray-500">Active Pipeline</h3>
            <Activity className="w-5 h-5 text-gray-400" />
          </div>
          <div className="text-3xl font-semibold text-gray-900 tracking-tight">
            <CountUp value={(dashboardData?.applications_by_status.captured || 0) + (dashboardData?.applications_by_status.drafted || 0)} />
          </div>
          <div className={cn("text-xs mt-1", dashboardData?.this_week_count ? "text-emerald-600" : "text-gray-500")}>
            +{dashboardData?.this_week_count} this week
          </div>
        </motion.div>

        {/* Avg Lint Score */}
        <motion.div variants={itemVariants} className="bg-gray-50 p-6 rounded-lg border border-gray-200 hover:shadow-md transition-shadow">
          <div className="flex justify-between items-start mb-4">
            <h3 className="text-sm font-medium text-gray-500">Avg Lint Score</h3>
            {/* Sparkline placeholder */}
            <div className="h-6 w-16">
              <ResponsiveContainer width="100%" height="100%">
                <LineChart data={lintTrendData.slice(-5)}>
                  <Line type="monotone" dataKey="score" stroke="#10b981" strokeWidth={2} dot={false} />
                </LineChart>
              </ResponsiveContainer>
            </div>
          </div>
          <div className={cn(
            "text-3xl font-semibold tracking-tight",
            (dashboardData?.avg_lint_score || 0) >= 0.8 ? "text-emerald-600" : 
            (dashboardData?.avg_lint_score || 0) >= 0.7 ? "text-amber-500" : "text-gray-900"
          )}>
            {dashboardData?.avg_lint_score ? dashboardData.avg_lint_score.toFixed(2) : '—'}
          </div>
          <div className="text-xs text-gray-500 mt-1">
            {dashboardData?.avg_lint_score ? 'Last 10 runs' : 'No runs yet'}
          </div>
        </motion.div>

        {/* Atoms Database */}
        <motion.div variants={itemVariants} className="bg-gray-50 p-6 rounded-lg border border-gray-200 hover:shadow-md transition-shadow">
          <div className="flex justify-between items-start mb-4">
            <h3 className="text-sm font-medium text-gray-500">Atoms Database</h3>
            <Database className="w-5 h-5 text-gray-400" />
          </div>
          <div className="text-3xl font-semibold text-gray-900 tracking-tight">
            <CountUp value={Object.values(atomsData?.recency_buckets || {}).reduce((a: number, b: number) => a + b, 0) as number} />
          </div>
          <div className={cn("text-xs mt-1", atomsData?.pending_count ? "text-amber-600" : "text-emerald-600")}>
            {atomsData?.pending_count ? `${atomsData.pending_count} pending review` : 'All reviewed'}
          </div>
        </motion.div>

      </div>

      {/* Needs Attention */}
      <motion.div variants={itemVariants} className="bg-white border border-gray-200 rounded-lg overflow-visible">
        <div className="px-6 py-4 border-b border-gray-200 flex items-center gap-2">
          <AlertCircle className="w-5 h-5 text-amber-500" />
          <h2 className="text-base font-semibold text-gray-900">Needs Attention</h2>
          {visibleAttentionItems.length > 0 && (
            <span className="bg-amber-100 text-amber-800 text-xs font-medium px-2 py-0.5 rounded-full transition-all">
              {visibleAttentionItems.length}
            </span>
          )}
        </div>
        
        <div className="divide-y divide-gray-100">
          {visibleAttentionItems.length === 0 ? (
            <div className="p-6 flex items-center gap-3 text-gray-500">
              <CheckCircle2 className="w-5 h-5 text-emerald-500" />
              <span>All clear — no applications need attention</span>
            </div>
          ) : (
            <AnimatePresence>
              {visibleAttentionItems.map((app) => (
                <motion.div 
                  key={app.application_id}
                  initial={{ opacity: 1, height: 'auto' }}
                  exit={{ opacity: 0, height: 0, overflow: 'hidden' }}
                  transition={{ duration: 0.3 }}
                  className="p-4 flex items-center justify-between hover:bg-gray-50 transition-colors"
                >
                  <div className="flex items-center gap-3">
                    <div className={cn(
                      "w-2.5 h-2.5 rounded-full",
                      app.status === 'captured' ? "bg-gray-400" : "bg-blue-400"
                    )} />
                    <div>
                      <div className="text-sm text-gray-900">
                        <span className="font-semibold">{app.company}</span> — {app.job_title}
                      </div>
                      <div className="text-xs text-gray-500 mt-0.5">
                        {app.reason}
                      </div>
                    </div>
                  </div>
                  <div className="relative">
                    {app.status === 'captured' ? (
                      <button 
                        data-testid="needs-attention-analyze"
                        onClick={() => handleAnalyze(app.application_id, app.company)}
                        disabled={analyzingIds.has(app.application_id) || analyzedIds.has(app.application_id)}
                        className={cn(
                          "text-xs font-medium border px-3 py-1.5 rounded transition-all flex items-center gap-2 w-28 justify-center",
                          analyzedIds.has(app.application_id) 
                            ? "border-emerald-200 text-emerald-600 bg-emerald-50" 
                            : "border-gray-300 text-gray-700 hover:bg-gray-50"
                        )}
                      >
                        {analyzingIds.has(app.application_id) ? (
                          <><Loader2 className="w-3 h-3 animate-spin" /> Analyzing...</>
                        ) : analyzedIds.has(app.application_id) ? (
                          "Done ✓"
                        ) : (
                          "Analyze Now"
                        )}
                      </button>
                    ) : app.status === 'drafted' ? (
                      <button 
                        data-testid="needs-attention-navigate"
                        onClick={() => navigate('/pipeline')}
                        className="text-xs font-medium border border-gray-300 text-gray-700 hover:bg-gray-50 px-3 py-1.5 rounded transition-all w-28 justify-center"
                      >
                        Review Draft
                      </button>
                    ) : app.status === 'interviewing' ? (
                      <button 
                        data-testid="needs-attention-navigate"
                        onClick={() => navigate('/pipeline')}
                        className="text-xs font-medium border border-gray-300 text-gray-700 hover:bg-gray-50 px-3 py-1.5 rounded transition-all w-28 justify-center"
                      >
                        Prepare
                      </button>
                    ) : (
                      <div className="relative">
                        <button 
                          data-testid="needs-attention-navigate"
                          onClick={() => setOpenDropdownId(openDropdownId === app.application_id ? null : app.application_id)}
                          disabled={updatedIds.has(app.application_id)}
                          className={cn(
                            "text-xs font-medium border px-3 py-1.5 rounded transition-all w-28 justify-center",
                            updatedIds.has(app.application_id)
                              ? "border-emerald-200 text-emerald-600 bg-emerald-50"
                              : "border-gray-300 text-gray-700 hover:bg-gray-50"
                          )}
                        >
                          {updatedIds.has(app.application_id) ? "Updated ✓" : "Update Status"}
                        </button>
                        {openDropdownId === app.application_id && (
                          <div className="absolute right-0 mt-1 w-32 bg-white border border-gray-200 rounded-md shadow-lg z-10 py-1">
                            {['Drafted', 'Applied', 'Interviewing', 'Rejected', 'Offer'].map(status => (
                              <button
                                key={status}
                                onClick={() => handleUpdateStatus(app.application_id, status)}
                                className="w-full text-left px-3 py-1.5 text-xs text-gray-700 hover:bg-gray-50"
                              >
                                {status}
                              </button>
                            ))}
                          </div>
                        )}
                      </div>
                    )}
                  </div>
                </motion.div>
              ))}
            </AnimatePresence>
          )}
        </div>
      </motion.div>

      {/* Application Search */}
      <motion.div variants={itemVariants} className="space-y-4">
        <div className="flex items-center justify-between">
          <h2 className="text-base font-semibold text-gray-900">Application Search</h2>
        </div>
        
        <div className="bg-white border border-gray-200 rounded-lg p-4 space-y-4">
          {/* Filters */}
          <div className="grid grid-cols-1 md:grid-cols-4 gap-4">
            <div className="relative">
              <input 
                type="text" 
                placeholder="Filter by company..." 
                value={searchQuery}
                onChange={(e) => setSearchQuery(e.target.value)}
                className="w-full pl-3 pr-3 py-2 border border-gray-300 rounded-md text-sm focus:outline-none focus:ring-2 focus:ring-blue-500 focus:border-transparent"
              />
            </div>
            <div className="relative">
              <input 
                type="text" 
                placeholder="Filter by role..." 
                value={roleFilter}
                onChange={(e) => setRoleFilter(e.target.value)}
                className="w-full pl-3 pr-3 py-2 border border-gray-300 rounded-md text-sm focus:outline-none focus:ring-2 focus:ring-blue-500 focus:border-transparent"
              />
            </div>
            <select 
              value={statusFilter}
              onChange={(e) => setStatusFilter(e.target.value)}
              className="w-full pl-3 pr-8 py-2 border border-gray-300 rounded-md text-sm focus:outline-none focus:ring-2 focus:ring-blue-500 focus:border-transparent bg-white"
            >
              <option>All</option>
              <option>Captured</option>
              <option>Drafted</option>
              <option>Applied</option>
              <option>Interviewing</option>
              <option>Rejected</option>
              <option>Offer</option>
            </select>
            <input 
              type="date" 
              value={dateFilter}
              onChange={(e) => setDateFilter(e.target.value)}
              className="w-full pl-3 pr-3 py-2 border border-gray-300 rounded-md text-sm focus:outline-none focus:ring-2 focus:ring-blue-500 focus:border-transparent"
            />
          </div>

          {/* Results Table */}
          <div className="overflow-hidden rounded-md border border-gray-200">
            {filteredResults.length === 0 ? (
              <div className="p-8 text-center text-gray-500 text-sm">
                {isEmpty ? "No applications yet." : "No applications match your filters."}
              </div>
            ) : (
              <table className="w-full text-left text-sm">
                <thead className="bg-gray-50 border-b border-gray-200">
                  <tr>
                    <th className="px-4 py-3 font-medium text-gray-500 uppercase tracking-wider text-xs">Company</th>
                    <th className="px-4 py-3 font-medium text-gray-500 uppercase tracking-wider text-xs">Role</th>
                    <th className="px-4 py-3 font-medium text-gray-500 uppercase tracking-wider text-xs">Status</th>
                    <th className="px-4 py-3 font-medium text-gray-500 uppercase tracking-wider text-xs">Date</th>
                    <th className="px-4 py-3 font-medium text-gray-500 uppercase tracking-wider text-xs">Score</th>
                  </tr>
                </thead>
                <tbody className="divide-y divide-gray-100">
                  {filteredResults.map((app) => (
                    <tr 
                      key={app.application_id} 
                      onClick={() => navigate('/pipeline')}
                      className="hover:bg-blue-50 transition-colors cursor-pointer group relative"
                    >
                      <td className="px-4 py-3 font-medium text-gray-900">{app.company}</td>
                      <td className="px-4 py-3 text-gray-600">{app.job_title}</td>
                      <td className="px-4 py-3">
                        <span className={cn(
                          "inline-flex items-center px-2 py-0.5 rounded-full text-xs font-medium",
                          app.status.toLowerCase() === 'captured' && "bg-gray-100 text-gray-600",
                          app.status.toLowerCase() === 'drafted' && "bg-blue-50 text-blue-600",
                          app.status.toLowerCase() === 'applied' && "bg-green-50 text-green-600",
                          app.status.toLowerCase() === 'interviewing' && "bg-purple-50 text-purple-600",
                          app.status.toLowerCase() === 'rejected' && "bg-red-50 text-red-600",
                          app.status.toLowerCase() === 'offer' && "bg-amber-50 text-amber-700",
                        )}>
                          {app.status}
                        </span>
                      </td>
                      <td className="px-4 py-3 text-gray-500">{formatDistanceToNow(new Date(app.captured_at), { addSuffix: true })}</td>
                      <td className={cn(
                        "px-4 py-3 font-medium relative",
                        (app.lint_score || 0) >= 0.8 ? "text-emerald-600" : 
                        (app.lint_score || 0) >= 0.7 ? "text-amber-500" : 
                        app.lint_score ? "text-red-500" : "text-gray-400"
                      )}>
                        {app.lint_score ? app.lint_score.toFixed(2) : '—'}
                        <div className="absolute right-4 top-1/2 -translate-y-1/2 opacity-0 group-hover:opacity-100 transition-opacity text-blue-600 text-xs font-medium flex items-center gap-1">
                          View in Pipeline <ArrowRight className="w-3 h-3" />
                        </div>
                      </td>
                    </tr>
                  ))}
                </tbody>
              </table>
            )}
          </div>
        </div>
      </motion.div>

      {/* Insights & Activity Grid */}
      <div className="grid grid-cols-1 lg:grid-cols-5 gap-8">
        {/* Insights (Left 3 cols) */}
        <motion.div variants={itemVariants} className="lg:col-span-3 space-y-6">
          <h2 className="text-base font-semibold text-gray-900">Insights</h2>
          
          <div className="bg-white p-6 rounded-lg border border-gray-200 space-y-8">
            {/* Lint Score Trend */}
            <div>
              <h3 className="text-sm font-medium text-gray-500 mb-4">Lint Score Trend</h3>
              {isEmpty ? (
                <div className="h-48 flex items-center justify-center text-gray-400 text-sm bg-gray-50 rounded border border-dashed border-gray-200">
                  No lint scores yet. Generate your first resume to see trends.
                </div>
              ) : (
                <div className="h-48">
                  <ResponsiveContainer width="100%" height="100%">
                    <LineChart data={lintTrendData}>
                      <CartesianGrid strokeDasharray="3 3" vertical={false} stroke="#e5e7eb" />
                      <XAxis dataKey="name" axisLine={false} tickLine={false} tick={{fontSize: 10, fill: '#6b7280'}} />
                      <YAxis domain={[0, 1]} axisLine={false} tickLine={false} tick={{fontSize: 10, fill: '#6b7280'}} />
                      <Tooltip 
                        contentStyle={{ backgroundColor: '#fff', borderRadius: '8px', border: '1px solid #e5e7eb', boxShadow: '0 4px 6px -1px rgb(0 0 0 / 0.1)' }}
                        itemStyle={{ fontSize: '12px', color: '#111827' }}
                      />
                      <Line type="monotone" dataKey="score" stroke="#3b82f6" strokeWidth={2} dot={{ r: 3, fill: '#3b82f6' }} activeDot={{ r: 5 }} />
                    </LineChart>
                  </ResponsiveContainer>
                </div>
              )}
            </div>

            {/* Status Distribution */}
            <div>
              <h3 className="text-sm font-medium text-gray-500 mb-4">Status Distribution</h3>
               {isEmpty ? (
                <div className="h-32 flex items-center justify-center text-gray-400 text-sm bg-gray-50 rounded border border-dashed border-gray-200">
                  No applications yet.
                </div>
              ) : (
                <div className="h-48">
                  <ResponsiveContainer width="100%" height="100%">
                    <BarChart layout="vertical" data={statusDistributionData} margin={{ left: 20 }}>
                      <CartesianGrid strokeDasharray="3 3" horizontal={false} stroke="#e5e7eb" />
                      <XAxis type="number" hide />
                      <YAxis dataKey="name" type="category" width={80} axisLine={false} tickLine={false} tick={{fontSize: 11, fill: '#4b5563'}} />
                      <Tooltip cursor={{fill: 'transparent'}} />
                      <Bar dataKey="count" radius={[0, 4, 4, 0]} barSize={20}>
                        {statusDistributionData.map((entry, index) => (
                          <Cell key={`cell-${index}`} fill={entry.color} />
                        ))}
                      </Bar>
                    </BarChart>
                  </ResponsiveContainer>
                </div>
              )}
            </div>
          </div>
        </motion.div>

        {/* Recent Activity (Right 2 cols) */}
        <motion.div variants={itemVariants} className="lg:col-span-2 space-y-6">
          <h2 className="text-base font-semibold text-gray-900">Recent Activity</h2>
          
          <div className="bg-white p-6 rounded-lg border border-gray-200 h-full">
            {isEmpty ? (
              <div className="flex flex-col items-center justify-center h-full text-center py-12">
                <div className="w-12 h-12 bg-gray-100 rounded-full flex items-center justify-center mb-3">
                  <Activity className="w-6 h-6 text-gray-400" />
                </div>
                <p className="text-sm text-gray-500">No recent activity.</p>
                <p className="text-xs text-gray-400 mt-1">Capture a job description to get started.</p>
              </div>
            ) : (
              <div className="relative pl-4 border-l border-gray-200 space-y-8">
                {/* Mock Activity Items */}
                {[
                  { type: 'captured', text: 'New application captured — Stripe', time: '2h ago', color: 'bg-blue-500' },
                  { type: 'analysis', text: 'Analysis completed — Vercel', time: '1d ago', color: 'bg-emerald-500' },
                  { type: 'run', text: 'Resume generated — Figma', time: '2d ago', color: 'bg-purple-500' },
                  { type: 'captured', text: 'New application captured — Notion', time: '3d ago', color: 'bg-blue-500' },
                  { type: 'analysis', text: 'Analysis completed — Anthropic', time: '6d ago', color: 'bg-emerald-500' },
                ].map((item, i) => (
                  <div key={i} className="relative">
                    <div className={cn("absolute -left-[21px] top-1.5 w-2.5 h-2.5 rounded-full border-2 border-white ring-1 ring-gray-200", item.color)} />
                    <div className="text-sm font-medium text-gray-900">{item.text}</div>
                    <div className="text-xs text-gray-500 mt-0.5">{item.time}</div>
                  </div>
                ))}
              </div>
            )}
          </div>
        </motion.div>
      </div>

      {/* Empty State Overlay (if truly empty) */}
      {isEmpty && (
        <div className="fixed inset-0 bg-white/80 backdrop-blur-sm z-50 flex items-center justify-center">
          <div className="text-center max-w-md p-8">
            <div className="w-20 h-20 bg-gray-100 rounded-full flex items-center justify-center mx-auto mb-6">
              <Plus className="w-10 h-10 text-gray-400" />
            </div>
            <h2 className="text-2xl font-semibold text-gray-900 mb-2">Capture your first job description</h2>
            <p className="text-gray-500 mb-8">Open LinkedIn, click the extension icon, and your application will appear here instantly.</p>
            <button 
              onClick={() => setIsCaptureModalOpen(true)}
              className="px-6 py-3 bg-blue-600 text-white font-medium rounded-lg hover:bg-blue-700 transition-colors shadow-lg hover:shadow-xl transform hover:-translate-y-0.5 transition-all"
            >
              + Capture Manually
            </button>
          </div>
        </div>
      )}

      {/* Capture Modal */}
      <AnimatePresence>
        {isCaptureModalOpen && (
          <div className="fixed inset-0 z-50 flex items-center justify-center">
            <motion.div 
              initial={{ opacity: 0 }}
              animate={{ opacity: 1 }}
              exit={{ opacity: 0 }}
              className="absolute inset-0 bg-gray-900/50 backdrop-blur-sm"
              onClick={() => setIsCaptureModalOpen(false)}
            />
            <motion.div 
              initial={{ opacity: 0, scale: 0.95 }}
              animate={{ opacity: 1, scale: 1 }}
              exit={{ opacity: 0, scale: 0.95 }}
              transition={{ duration: 0.15 }}
              className="bg-white rounded-xl shadow-xl w-full max-w-lg relative z-10 overflow-hidden"
            >
              <div className="px-6 py-4 border-b border-gray-200 flex items-center justify-between">
                <h2 className="text-lg font-semibold text-gray-900">Capture Application</h2>
                <button onClick={() => setIsCaptureModalOpen(false)} className="text-gray-400 hover:text-gray-600">
                  <X className="w-5 h-5" />
                </button>
              </div>
              
              {captureStatus === 'success' ? (
                <div className="p-12 flex flex-col items-center justify-center text-center">
                  <div className="w-16 h-16 bg-emerald-100 rounded-full flex items-center justify-center mb-4">
                    <CheckCircle2 className="w-8 h-8 text-emerald-600" />
                  </div>
                  <h3 className="text-xl font-semibold text-gray-900 mb-2">Captured successfully</h3>
                  <p className="text-gray-500">The application has been added to your pipeline.</p>
                </div>
              ) : (
                <form onSubmit={handleCaptureSubmit} className="p-6 space-y-4">
                  <div>
                    <label className="block text-sm font-medium text-gray-700 mb-1">Company *</label>
                    <input 
                      type="text" 
                      value={captureForm.company}
                      onChange={e => setCaptureForm({...captureForm, company: e.target.value})}
                      className={cn(
                        "w-full px-3 py-2 border rounded-md text-sm focus:outline-none focus:ring-2 focus:ring-blue-500",
                        captureAttempted && !captureForm.company ? "border-red-500 focus:ring-red-500" : "border-gray-300"
                      )}
                    />
                  </div>
                  <div>
                    <label className="block text-sm font-medium text-gray-700 mb-1">Job Title *</label>
                    <input 
                      type="text" 
                      value={captureForm.title}
                      onChange={e => setCaptureForm({...captureForm, title: e.target.value})}
                      className={cn(
                        "w-full px-3 py-2 border rounded-md text-sm focus:outline-none focus:ring-2 focus:ring-blue-500",
                        captureAttempted && !captureForm.title ? "border-red-500 focus:ring-red-500" : "border-gray-300"
                      )}
                    />
                  </div>
                  <div>
                    <label className="block text-sm font-medium text-gray-700 mb-1">Location <span className="text-gray-400 font-normal">(optional)</span></label>
                    <input 
                      type="text" 
                      value={captureForm.location}
                      onChange={e => setCaptureForm({...captureForm, location: e.target.value})}
                      className="w-full px-3 py-2 border border-gray-300 rounded-md text-sm focus:outline-none focus:ring-2 focus:ring-blue-500"
                    />
                  </div>
                  <div>
                    <label className="block text-sm font-medium text-gray-700 mb-1">Description <span className="text-gray-400 font-normal">(optional)</span></label>
                    <textarea 
                      rows={4}
                      value={captureForm.description}
                      onChange={e => setCaptureForm({...captureForm, description: e.target.value})}
                      className="w-full px-3 py-2 border border-gray-300 rounded-md text-sm focus:outline-none focus:ring-2 focus:ring-blue-500 resize-none"
                    />
                  </div>
                  <div>
                    <label className="block text-sm font-medium text-gray-700 mb-1">Source URL <span className="text-gray-400 font-normal">(optional)</span></label>
                    <input 
                      type="url" 
                      value={captureForm.url}
                      onChange={e => setCaptureForm({...captureForm, url: e.target.value})}
                      className="w-full px-3 py-2 border border-gray-300 rounded-md text-sm focus:outline-none focus:ring-2 focus:ring-blue-500"
                    />
                  </div>
                  
                  <div className="pt-4 flex items-center justify-end gap-3 border-t border-gray-200 mt-6">
                    <button 
                      type="button"
                      onClick={() => setIsCaptureModalOpen(false)}
                      className="px-4 py-2 text-sm font-medium text-gray-700 hover:bg-gray-50 border border-gray-300 rounded-md transition-colors"
                    >
                      Cancel
                    </button>
                    <button 
                      type="submit"
                      disabled={captureStatus === 'loading'}
                      className="px-4 py-2 text-sm font-medium text-white bg-blue-600 hover:bg-blue-700 rounded-md transition-colors flex items-center gap-2 min-w-[100px] justify-center"
                    >
                      {captureStatus === 'loading' ? <><Loader2 className="w-4 h-4 animate-spin" /> Capturing...</> : 'Capture'}
                    </button>
                  </div>
                </form>
              )}
            </motion.div>
          </div>
        )}
      </AnimatePresence>

      {/* Toast Notification */}
      <AnimatePresence>
        {toastMessage && (
          <motion.div
            initial={{ opacity: 0, y: -20, x: 20 }}
            animate={{ opacity: 1, y: 0, x: 0 }}
            exit={{ opacity: 0, y: -20, x: 20 }}
            transition={{ type: "spring", stiffness: 300, damping: 25 }}
            className="fixed top-4 right-4 z-50 bg-white border border-gray-200 shadow-lg rounded-lg p-4 w-80 flex items-start gap-3"
          >
            <CheckCircle2 className="w-5 h-5 text-emerald-500 shrink-0 mt-0.5" />
            <div className="flex-1">
              <p className="text-sm font-medium text-gray-900">{toastMessage.company} analysis complete</p>
              <button 
                onClick={() => navigate('/pipeline')}
                className="text-sm text-blue-600 hover:text-blue-700 font-medium mt-1 flex items-center gap-1"
              >
                View in Pipeline <ArrowRight className="w-3 h-3" />
              </button>
            </div>
            <button 
              onClick={() => setToastMessage(null)}
              className="text-gray-400 hover:text-gray-600 shrink-0"
            >
              <X className="w-4 h-4" />
            </button>
          </motion.div>
        )}
      </AnimatePresence>
    </motion.div>
  );
}
