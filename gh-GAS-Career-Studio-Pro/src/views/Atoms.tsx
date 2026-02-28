import React, { useState } from 'react';
import { motion, AnimatePresence } from 'motion/react';
import { Search, RefreshCw, CheckCircle2 } from 'lucide-react';
import { BarChart, Bar, XAxis, YAxis, Tooltip, ResponsiveContainer, CartesianGrid, Cell } from 'recharts';

export default function Atoms() {
  const [activeTab, setActiveTab] = useState('review');
  const [pendingCount, setPendingCount] = useState(3);
  const [isEditing, setIsEditing] = useState(false);
  const [atomText, setAtomText] = useState("Led migration of 3 legacy systems to microservices architecture, reducing deployment time by 60%");
  
  // State for the card animation
  const [exitAction, setExitAction] = useState<'accept' | 'reject' | 'skip' | null>(null);
  const [skipKey, setSkipKey] = useState(0);

  const tabs = [
    { id: 'review', label: 'Review Queue' },
    { id: 'browse', label: 'Browse All' },
    { id: 'health', label: 'Health' }
  ];

  const handleAccept = () => {
    setExitAction('accept');
    setTimeout(() => {
      setPendingCount(prev => Math.max(0, prev - 1));
      setIsEditing(false);
      setTimeout(() => setExitAction(null), 300);
    }, 10);
  };

  const handleReject = () => {
    setExitAction('reject');
    setTimeout(() => {
      setPendingCount(prev => Math.max(0, prev - 1));
      setIsEditing(false);
      setTimeout(() => setExitAction(null), 300);
    }, 10);
  };

  const handleSkip = () => {
    setExitAction('skip');
    setTimeout(() => {
      setSkipKey(prev => prev + 1);
      setIsEditing(false);
      setTimeout(() => setExitAction(null), 300);
    }, 10);
  };

  React.useEffect(() => {
    window.__appState = {
      ...(window.__appState || {}),
      pendingCount: pendingCount,
    };
  }, [pendingCount]);

  return (
    <motion.div 
      initial={{ opacity: 0 }}
      animate={{ opacity: 1 }}
      exit={{ opacity: 0 }}
      transition={{ duration: 0.2 }}
      className="p-8 max-w-7xl mx-auto h-full flex flex-col"
    >
      <div className="flex items-center justify-between mb-8">
        <h1 className="text-2xl font-semibold text-gray-900">Atoms</h1>
      </div>

      <div className="flex items-center gap-6 border-b border-gray-200 mb-8">
        {tabs.map(tab => (
          <button
            key={tab.id}
            onClick={() => setActiveTab(tab.id)}
            className={`pb-3 text-sm font-medium border-b-2 transition-colors ${
              activeTab === tab.id 
                ? 'border-blue-500 text-blue-600' 
                : 'border-transparent text-gray-500 hover:text-gray-700 hover:border-gray-300'
            }`}
          >
            {tab.label}
          </button>
        ))}
      </div>

      <div className="flex-1">
        {activeTab === 'review' && (
          <div className="max-w-2xl mx-auto mt-12 relative overflow-hidden pb-12">
            <AnimatePresence mode="popLayout">
              {pendingCount > 0 ? (
                <motion.div
                  data-testid="review-queue-card"
                  key={`card-${pendingCount}-${skipKey}`}
                  initial={{ x: exitAction === 'skip' ? 100 : 0, scale: exitAction === 'skip' ? 1 : 0.95, opacity: 0 }}
                  animate={{ 
                    x: 0,
                    scale: 1,
                    opacity: 1,
                    backgroundColor: '#ffffff'
                  }}
                  exit={{
                    x: exitAction === 'accept' ? -100 : exitAction === 'skip' ? 100 : 0,
                    scale: exitAction === 'reject' ? 0.9 : 1,
                    opacity: 0,
                    backgroundColor: exitAction === 'accept' ? '#f0fdf4' : exitAction === 'reject' ? '#fef2f2' : '#ffffff'
                  }}
                  transition={{ duration: exitAction === 'reject' ? 0.15 : 0.2 }}
                  className="bg-white border border-gray-200 rounded-xl shadow-sm overflow-hidden"
                >
                  <div className="p-6 border-b border-gray-100">
                    <div className="flex items-center justify-between mb-4">
                      <span className="text-xs font-bold tracking-wider text-amber-600 bg-amber-50 px-2 py-1 rounded uppercase">Pending Review</span>
                      <span className="text-xs font-medium text-gray-500 uppercase tracking-wider">Type: achievement · Strength: 0.92</span>
                    </div>
                    
                    {isEditing ? (
                      <textarea
                        value={atomText}
                        onChange={(e) => setAtomText(e.target.value)}
                        className="w-full text-lg text-gray-900 font-medium leading-relaxed mb-6 p-3 border border-blue-300 rounded-lg focus:outline-none focus:ring-2 focus:ring-blue-500 resize-none"
                        rows={4}
                        autoFocus
                      />
                    ) : (
                      <p className="text-lg text-gray-900 font-medium leading-relaxed mb-6">
                        "{atomText}"
                      </p>
                    )}

                    <div className="text-sm text-gray-500 flex flex-col gap-1">
                      <div><span className="font-medium text-gray-700">Source:</span> resume_v3.pdf</div>
                      <div><span className="font-medium text-gray-700">Role:</span> Acme Corp, Senior Engineer (2022–2024)</div>
                    </div>
                  </div>
                  <div className="bg-gray-50 px-6 py-4 flex items-center gap-3">
                    {isEditing ? (
                      <>
                        <button data-testid="atom-accept" onClick={handleAccept} className="px-4 py-2 bg-blue-600 text-white text-sm font-medium rounded-md hover:bg-blue-700 transition-colors flex items-center gap-2">
                          <CheckCircle2 className="w-4 h-4" /> Accept Edit
                        </button>
                        <button onClick={() => setIsEditing(false)} className="px-4 py-2 bg-white border border-gray-300 text-gray-700 text-sm font-medium rounded-md hover:bg-gray-50 transition-colors">
                          Cancel
                        </button>
                      </>
                    ) : (
                      <>
                        <button data-testid="atom-accept" onClick={handleAccept} className="px-4 py-2 bg-blue-600 text-white text-sm font-medium rounded-md hover:bg-blue-700 transition-colors">Accept</button>
                        <button data-testid="atom-edit" onClick={() => setIsEditing(true)} className="px-4 py-2 bg-white border border-gray-300 text-gray-700 text-sm font-medium rounded-md hover:bg-gray-50 transition-colors">Edit</button>
                        <button data-testid="atom-reject" onClick={handleReject} className="px-4 py-2 bg-white border border-gray-300 text-red-600 text-sm font-medium rounded-md hover:bg-red-50 transition-colors">Reject</button>
                        <div className="flex-1" />
                        <button data-testid="atom-skip" onClick={handleSkip} className="px-4 py-2 text-gray-500 text-sm font-medium hover:text-gray-700 transition-colors">Skip</button>
                      </>
                    )}
                  </div>
                </motion.div>
              ) : (
                <motion.div
                  initial={{ opacity: 0, scale: 0.95 }}
                  animate={{ opacity: 1, scale: 1 }}
                  className="bg-white border border-gray-200 rounded-xl shadow-sm p-12 flex flex-col items-center justify-center text-center"
                >
                  <div className="w-16 h-16 bg-emerald-100 rounded-full flex items-center justify-center mb-4">
                    <CheckCircle2 className="w-8 h-8 text-emerald-600" />
                  </div>
                  <h3 className="text-xl font-semibold text-gray-900 mb-2">Queue empty</h3>
                  <p className="text-gray-500">You've reviewed all pending atoms.</p>
                </motion.div>
              )}
            </AnimatePresence>
            
            {pendingCount > 0 && (
              <div data-testid="pending-counter" className="text-center mt-6 text-sm text-gray-500 transition-all">
                1 of {pendingCount} pending
              </div>
            )}
          </div>
        )}

        {activeTab === 'browse' && (
          <div className="space-y-4">
            <div className="flex items-center gap-4">
              <div className="relative flex-1 max-w-md">
                <Search className="absolute left-3 top-1/2 -translate-y-1/2 w-4 h-4 text-gray-400" />
                <input 
                  type="text" 
                  placeholder="Search atoms..." 
                  className="w-full pl-9 pr-3 py-2 border border-gray-300 rounded-md text-sm focus:outline-none focus:ring-2 focus:ring-blue-500"
                />
              </div>
              <select className="py-2 pl-3 pr-8 border border-gray-300 rounded-md text-sm bg-white">
                <option>All Types</option>
                <option>Achievement</option>
                <option>Project</option>
                <option>Leadership</option>
              </select>
              <select className="py-2 pl-3 pr-8 border border-gray-300 rounded-md text-sm bg-white">
                <option>All Statuses</option>
                <option>Active</option>
                <option>Pending</option>
                <option>Retired</option>
              </select>
            </div>

            <div className="bg-white border border-gray-200 rounded-lg overflow-hidden">
              <table className="w-full text-left text-sm">
                <thead className="bg-gray-50 border-b border-gray-200">
                  <tr>
                    <th className="px-4 py-3 font-medium text-gray-500 uppercase tracking-wider text-xs">Type</th>
                    <th className="px-4 py-3 font-medium text-gray-500 uppercase tracking-wider text-xs">Text Preview</th>
                    <th className="px-4 py-3 font-medium text-gray-500 uppercase tracking-wider text-xs">Role</th>
                    <th className="px-4 py-3 font-medium text-gray-500 uppercase tracking-wider text-xs">Score</th>
                    <th className="px-4 py-3 font-medium text-gray-500 uppercase tracking-wider text-xs">Status</th>
                  </tr>
                </thead>
                <tbody className="divide-y divide-gray-100">
                  {[
                    { type: 'achievement', text: 'Led migration of 3 legacy systems...', role: 'Senior Engineer', score: 0.92, status: 'active' },
                    { type: 'project', text: 'Built real-time analytics dashboard...', role: 'Frontend Dev', score: 0.85, status: 'active' },
                    { type: 'leadership', text: 'Mentored 4 junior developers...', role: 'Senior Engineer', score: 0.78, status: 'active' },
                    { type: 'achievement', text: 'Reduced API latency by 40%...', role: 'Backend Dev', score: 0.88, status: 'pending' },
                    { type: 'skill', text: 'Expert in React, TypeScript, Node.js', role: 'Full Stack', score: 0.65, status: 'retired' },
                  ].map((atom, i) => (
                    <tr key={i} className="hover:bg-gray-50">
                      <td className="px-4 py-3 text-gray-600 capitalize">{atom.type}</td>
                      <td className="px-4 py-3 font-medium text-gray-900 truncate max-w-xs">{atom.text}</td>
                      <td className="px-4 py-3 text-gray-500">{atom.role}</td>
                      <td className="px-4 py-3 text-gray-600">{atom.score}</td>
                      <td className="px-4 py-3">
                        <span className={`inline-flex items-center px-2 py-0.5 rounded-full text-xs font-medium ${
                          atom.status === 'active' ? 'bg-green-50 text-green-700' :
                          atom.status === 'pending' ? 'bg-amber-50 text-amber-700' :
                          'bg-gray-100 text-gray-600'
                        }`}>
                          {atom.status}
                        </span>
                      </td>
                    </tr>
                  ))}
                </tbody>
              </table>
            </div>
          </div>
        )}

        {activeTab === 'health' && (
          <div className="space-y-8 max-w-4xl">
            <div className="grid grid-cols-3 gap-6">
              <div className="bg-white p-6 rounded-lg border border-gray-200">
                <div className="text-3xl font-semibold text-gray-900 mb-1">47</div>
                <div className="text-sm text-gray-500">total atoms</div>
              </div>
              <div className="bg-white p-6 rounded-lg border border-gray-200">
                <div className="text-3xl font-semibold text-amber-600 mb-1">3</div>
                <div className="text-sm text-gray-500">pending review</div>
              </div>
              <div className="bg-white p-6 rounded-lg border border-gray-200">
                <div className="text-3xl font-semibold text-red-600 mb-1">4</div>
                <div className="text-sm text-gray-500">zero selections</div>
              </div>
            </div>

            <div className="bg-white p-6 rounded-lg border border-gray-200">
              <div className="flex items-center justify-between mb-6">
                <h3 className="text-base font-semibold text-gray-900">Atom Freshness</h3>
                <button className="flex items-center gap-2 px-3 py-1.5 border border-gray-300 text-gray-700 text-sm font-medium rounded hover:bg-gray-50 transition-colors">
                  <RefreshCw className="w-4 h-4" /> Rebuild Embeddings
                </button>
              </div>
              <div className="h-48">
                <ResponsiveContainer width="100%" height="100%">
                  <BarChart layout="vertical" data={[
                    { name: '<6mo', count: 28, color: '#4ade80' },
                    { name: '6-18mo', count: 12, color: '#fbbf24' },
                    { name: '18-36mo', count: 5, color: '#f97316' },
                    { name: '3+yr', count: 2, color: '#ef4444' },
                  ]} margin={{ left: 40 }}>
                    <CartesianGrid strokeDasharray="3 3" horizontal={false} stroke="#e5e7eb" />
                    <XAxis type="number" hide />
                    <YAxis dataKey="name" type="category" axisLine={false} tickLine={false} tick={{fontSize: 12, fill: '#4b5563'}} />
                    <Tooltip cursor={{fill: 'transparent'}} />
                    <Bar dataKey="count" radius={[0, 4, 4, 0]} barSize={24}>
                      {
                        [
                          { name: '<6mo', count: 28, color: '#4ade80' },
                          { name: '6-18mo', count: 12, color: '#fbbf24' },
                          { name: '18-36mo', count: 5, color: '#f97316' },
                          { name: '3+yr', count: 2, color: '#ef4444' },
                        ].map((entry, index) => (
                          <Cell key={`cell-${index}`} fill={entry.color} />
                        ))
                      }
                    </Bar>
                  </BarChart>
                </ResponsiveContainer>
              </div>
            </div>
          </div>
        )}
      </div>
    </motion.div>
  );
}
