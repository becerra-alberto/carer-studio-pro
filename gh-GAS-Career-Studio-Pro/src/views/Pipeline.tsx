import React, { useState, useEffect } from 'react';
import { Search, ChevronRight, CheckCircle2, Circle, Lock, Loader2, X, Plus } from 'lucide-react';
import { Link } from 'react-router-dom';
import { motion, AnimatePresence } from 'motion/react';
import { cn } from '../lib/utils';

export default function Pipeline() {
  const [gateAState, setGateAState] = useState<'locked' | 'analyzing' | 'review' | 'confirming' | 'confirmed'>('locked');
  const [gateBState, setGateBState] = useState<'locked' | 'ready' | 'generating' | 'populated' | 'confirming' | 'confirmed'>('locked');
  const [gateCState, setGateCState] = useState<'locked' | 'generating' | 'populated' | 'rendering' | 'rendered'>('locked');
  
  // Gate B State
  const [atoms, setAtoms] = useState([
    { id: 1, score: 0.94, type: 'achievement', text: "Led migration of 3 legacy systems to microservices architecture, reducing deployment time by 60%", covers: ['python', 'distributed systems'], checked: true },
    { id: 2, score: 0.91, type: 'skill_evidence', text: "Designed and maintained high-availability APIs serving 10M+ requests/day using Python and FastAPI", covers: ['python', 'backend'], checked: true },
    { id: 3, score: 0.87, type: 'achievement', text: "Reduced infrastructure costs by 35% through distributed caching and queue-based architecture", covers: ['distributed systems'], checked: true },
    { id: 4, score: 0.82, type: 'project', text: "Built real-time event pipeline processing 50GB/day with 99.9% uptime on AWS ECS + Kinesis", covers: ['distributed systems', 'aws'], checked: true },
    { id: 5, score: 0.79, type: 'leadership', text: "Mentored 4 junior engineers across 3 teams, improving sprint velocity by 25% over two quarters", covers: ['leadership'], checked: true },
    { id: 6, score: 0.74, type: 'responsibility', text: "Owned backend architecture decisions for core payments product serving 3 geographic regions", covers: ['distributed systems', 'backend'], checked: true }
  ]);

  // Gate C State
  const [downloadState, setDownloadState] = useState({ resume: 'idle', coverLetter: 'idle' });
  const [statusBadge, setStatusBadge] = useState('captured');

  // Gate A Form State
  const [roleArchetype, setRoleArchetype] = useState('Engineering');
  const [seniority, setSeniority] = useState('Senior');
  const [mustHaves, setMustHaves] = useState([
    { text: 'Python', checked: true },
    { text: 'Distributed systems', checked: true },
    { text: 'AWS', checked: true }
  ]);
  const [niceToHaves, setNiceToHaves] = useState(['Go', 'Kubernetes', 'Terraform']);
  const [keywords, setKeywords] = useState(['python', 'distributed systems', 'backend', 'api design', 'cloud infrastructure']);
  const [weights, setWeights] = useState({ keyword: 0.40, domain: 0.30, impact: 0.20, leadership: 0.10 });
  const [companyContext, setCompanyContext] = useState("Stripe is a global payments infrastructure company. Strong emphasis on reliability, distributed systems, and engineering excellence.");

  // Derived Gate B State
  const selectedCount = atoms.filter(a => a.checked).length + 6;
  const totalCandidates = 47;
  const activeMustHaves = mustHaves.filter(m => m.checked);
  const coveredMustHaves = activeMustHaves.filter(mh => 
    atoms.some(a => a.checked && a.covers.includes(mh.text.toLowerCase()))
  );
  const coverageRatio = activeMustHaves.length > 0 ? coveredMustHaves.length / activeMustHaves.length : 0;

  const [newMustHave, setNewMustHave] = useState('');
  const [showAddMustHave, setShowAddMustHave] = useState(false);
  const [newNiceToHave, setNewNiceToHave] = useState('');
  const [showAddNiceToHave, setShowAddNiceToHave] = useState(false);
  const [newKeyword, setNewKeyword] = useState('');
  const [showAddKeyword, setShowAddKeyword] = useState(false);

  const weightSum = Number((weights.keyword + weights.domain + weights.impact + weights.leadership).toFixed(2));
  const isWeightValid = weightSum === 1.0;

  const handleAnalyzeClick = () => {
    setGateAState('analyzing');
    setTimeout(() => {
      setGateAState('review');
      // Slightly vary a field to simulate fresh LLM call
      setKeywords(prev => {
        if (prev.includes('api design')) {
          return prev.filter(k => k !== 'api design').concat('rest apis');
        }
        return prev;
      });
    }, 2500);
  };

  const handleConfirmClick = () => {
    setGateAState('confirming');
    setTimeout(() => {
      setGateAState('confirmed');
      setGateBState('ready');
    }, 1000);
  };

  const handleGateBGenerate = () => {
    setGateBState('generating');
    setTimeout(() => {
      setGateBState('populated');
    }, 2000);
  };

  const handleGateBConfirm = () => {
    setGateBState('confirming');
    setTimeout(() => {
      setGateBState('confirmed');
      setGateCState('generating');
      setTimeout(() => {
        setGateCState('populated');
      }, 2000);
    }, 1000);
  };

  const handleGateBReset = () => {
    setAtoms(atoms.map(a => ({ ...a, checked: true })));
  };

  const handleGateCRender = () => {
    setGateCState('rendering');
    setTimeout(() => {
      setGateCState('rendered');
      setStatusBadge('drafted');
    }, 1500);
  };

  const handleGateCRegenerate = () => {
    setGateCState('generating');
    setTimeout(() => {
      setGateCState('populated');
    }, 2000);
  };

  const handleDownload = (doc: 'resume' | 'coverLetter') => {
    setDownloadState(prev => ({ ...prev, [doc]: 'preparing' }));
    setTimeout(() => {
      setDownloadState(prev => ({ ...prev, [doc]: 'downloaded' }));
    }, 500);
  };

  const handleWeightChange = (key: keyof typeof weights, value: number) => {
    const oldVal = weights[key];
    const diff = value - oldVal;
    
    // Simple proportional adjustment for others
    const others = Object.keys(weights).filter(k => k !== key) as (keyof typeof weights)[];
    const otherSum = others.reduce((sum: number, k) => sum + weights[k], 0);
    
    if (otherSum === 0) return; // Avoid division by zero if all others are 0

    const newWeights = { ...weights, [key]: value };
    
    others.forEach(k => {
      const proportion = weights[k] / otherSum;
      newWeights[k] = Math.max(0, Number((weights[k] - (diff * proportion)).toFixed(2)));
    });

    // Fix rounding errors to ensure exact sum of 1.0
    const currentSum = Number((newWeights.keyword + newWeights.domain + newWeights.impact + newWeights.leadership).toFixed(2));
    if (currentSum !== 1.0) {
        // adjust the largest other weight to make up the difference
        let largestOther = others[0];
        for(let i=1; i<others.length; i++) {
            if(newWeights[others[i]] > newWeights[largestOther]) largestOther = others[i];
        }
        newWeights[largestOther] = Number((newWeights[largestOther] + (1.0 - currentSum)).toFixed(2));
    }

    setWeights(newWeights);
  };

  useEffect(() => {
    window.__appState = {
      ...(window.__appState || {}),
      selectedApplicationId: 'app-1', // Mocked as there's no actual selectedApp state in this view yet
      gateAState: gateAState === 'review' || gateAState === 'confirming' ? 'populated' : gateAState,
      gateBState: gateBState,
      gateCState: gateCState,
      statusBadge: statusBadge,
    };
  }, [gateAState, gateBState, gateCState, statusBadge]);

  return (
    <motion.div 
      initial={{ opacity: 0 }}
      animate={{ opacity: 1 }}
      exit={{ opacity: 0 }}
      transition={{ duration: 0.2 }}
      className="flex h-full"
    >
      {/* Left Panel */}
      <div className="w-[280px] border-r border-gray-200 bg-gray-50 flex flex-col h-full">
        <div className="p-4 border-b border-gray-200">
          <h2 className="text-lg font-semibold text-gray-900 mb-4">Pipeline</h2>
          <div className="relative">
            <Search className="absolute left-3 top-1/2 -translate-y-1/2 w-4 h-4 text-gray-400" />
            <input 
              type="text" 
              placeholder="Search applications..." 
              className="w-full pl-9 pr-3 py-2 bg-white border border-gray-300 rounded-md text-sm focus:outline-none focus:ring-2 focus:ring-blue-500"
            />
          </div>
        </div>
        
        <div className="flex-1 overflow-y-auto p-3 space-y-2">
          {/* Card 1 (Active) */}
          <div className="bg-white p-3 rounded-lg border border-blue-200 shadow-sm cursor-pointer relative overflow-hidden">
            <div className="absolute left-0 top-0 bottom-0 w-1 bg-blue-500" />
            <div className="flex items-center gap-2 mb-1">
              <div className="w-2 h-2 rounded-full bg-gray-400" />
              <div className="font-semibold text-sm text-gray-900 truncate">Stripe</div>
            </div>
            <div className="text-sm text-gray-600 truncate mb-2">Senior Backend Engineer</div>
            <div className="text-xs text-gray-500">captured · 2h ago</div>
          </div>

          {/* Card 2 */}
          <div className="bg-white p-3 rounded-lg border border-gray-200 hover:border-gray-300 cursor-pointer transition-colors">
            <div className="flex items-center gap-2 mb-1">
              <div className="w-2 h-2 rounded-full bg-blue-400" />
              <div className="font-semibold text-sm text-gray-900 truncate">Notion</div>
            </div>
            <div className="text-sm text-gray-600 truncate mb-2">Staff Product Manager</div>
            <div className="text-xs text-gray-500">drafted · 3d ago</div>
          </div>

          {/* Card 3 */}
          <div className="bg-white p-3 rounded-lg border border-gray-200 hover:border-gray-300 cursor-pointer transition-colors">
            <div className="flex items-center gap-2 mb-1">
              <div className="w-2 h-2 rounded-full bg-green-400" />
              <div className="font-semibold text-sm text-gray-900 truncate">Vercel</div>
            </div>
            <div className="text-sm text-gray-600 truncate mb-2">Staff Software Engineer</div>
            <div className="text-xs text-gray-500">applied · 2d ago · Score: 0.91</div>
          </div>
        </div>
        
        <div className="p-4 border-t border-gray-200 bg-gray-50">
          <Link to="/" className="text-sm text-gray-500 hover:text-gray-900 flex items-center gap-1 transition-colors">
            More applications in Dashboard <ChevronRight className="w-4 h-4" />
          </Link>
        </div>
      </div>

      {/* Right Panel */}
      <div className="flex-1 bg-white overflow-y-auto p-8">
        <div className="max-w-3xl mx-auto">
          <div className="flex items-center gap-3 mb-8">
            <h1 className="text-2xl font-semibold text-gray-900">Stripe — Senior Backend Engineer</h1>
            <span className={cn("px-2.5 py-1 rounded-full text-xs font-medium", statusBadge === 'captured' ? "bg-gray-100 text-gray-600" : "bg-blue-100 text-blue-700")}>{statusBadge}</span>
          </div>

          {/* Stepper */}
          <div className="flex items-center justify-between mb-12 relative">
            <div className="absolute left-0 top-1/2 -translate-y-1/2 w-full h-0.5 bg-gray-200 -z-10" />
            
            {['Captured', 'Analyzed', 'Drafted', 'Applied', 'Interviewing', 'Offer'].map((step, i) => {
              const isCompleted = i === 0 || 
                                  (i === 1 && gateAState === 'confirmed') || 
                                  (i === 2 && gateBState === 'confirmed');
              const isCurrent = (i === 1 && gateAState !== 'confirmed' && gateAState !== 'locked') ||
                                (i === 2 && gateAState === 'confirmed' && gateBState !== 'confirmed');

              return (
                <div key={step} className="flex flex-col items-center gap-2 bg-white px-2">
                  {isCompleted ? (
                    <CheckCircle2 className="w-6 h-6 text-blue-500 bg-white" />
                  ) : isCurrent ? (
                    <div className="w-6 h-6 rounded-full border-2 border-blue-500 bg-white flex items-center justify-center">
                      <div className="w-2 h-2 rounded-full bg-blue-500" />
                    </div>
                  ) : (
                    <Circle className="w-6 h-6 text-gray-300 bg-white fill-white" />
                  )}
                  <span className={cn(
                    "text-xs font-medium",
                    isCompleted || isCurrent ? 'text-gray-900' : 'text-gray-400'
                  )}>{step}</span>
                </div>
              );
            })}
          </div>

          {/* Sections */}
          <div className="space-y-4 pb-24">
            {/* Gate A */}
            <div data-testid="gate-a" data-state={gateAState === 'review' || gateAState === 'confirming' ? 'populated' : gateAState} className={cn("border rounded-lg overflow-hidden transition-colors", gateAState === 'confirmed' ? "border-emerald-200" : "border-gray-200")}>
              <div className={cn("px-6 py-4 flex items-center justify-between border-b", gateAState === 'confirmed' ? "bg-emerald-50 border-emerald-100" : "bg-gray-50 border-gray-200")}>
                <div className="flex items-center gap-3">
                  <h3 className={cn("font-semibold", gateAState === 'confirmed' ? "text-emerald-900" : "text-gray-900")}>JD Analysis (Gate A)</h3>
                  {gateAState === 'confirmed' && <span className="flex items-center gap-1 text-xs font-medium text-emerald-700"><CheckCircle2 className="w-3.5 h-3.5" /> Confirmed</span>}
                </div>
                
                {gateAState === 'locked' && (
                  <button data-testid="gate-a-analyze" onClick={handleAnalyzeClick} className="px-4 py-1.5 bg-blue-600 hover:bg-blue-700 text-white text-sm font-medium rounded-md transition-colors">
                    Analyze
                  </button>
                )}
                {gateAState === 'analyzing' && (
                  <button data-testid="gate-a-analyze" disabled className="px-4 py-1.5 bg-blue-600 text-white text-sm font-medium rounded-md flex items-center gap-2 opacity-80 cursor-not-allowed">
                    <Loader2 className="w-4 h-4 animate-spin" /> Analyzing...
                  </button>
                )}
                {(gateAState === 'review' || gateAState === 'confirming') && (
                  <button data-testid="gate-a-reanalyze" onClick={handleAnalyzeClick} disabled={gateAState === 'confirming'} className="px-3 py-1.5 text-gray-600 hover:bg-gray-200 bg-gray-100 text-sm font-medium rounded-md transition-colors">
                    Re-analyze
                  </button>
                )}
                {gateAState === 'confirmed' && (
                  <button data-testid="gate-a-edit" onClick={() => setGateAState('review')} className="px-3 py-1.5 text-emerald-700 hover:bg-emerald-100 bg-emerald-50 border border-emerald-200 text-sm font-medium rounded-md transition-colors">
                    Edit
                  </button>
                )}
              </div>

              <AnimatePresence mode="wait">
                {(gateAState === 'locked' || gateAState === 'analyzing') && (
                  <motion.div 
                    key="locked"
                    initial={{ opacity: 0, height: 0 }}
                    animate={{ opacity: 1, height: 'auto' }}
                    exit={{ opacity: 0, height: 0 }}
                    className="p-12 flex flex-col items-center justify-center text-gray-400 bg-white"
                  >
                    {gateAState === 'locked' ? (
                      <>
                        <Lock className="w-8 h-8 mb-3 text-gray-300" />
                        <p>Run analysis to unlock</p>
                      </>
                    ) : (
                      <>
                        <Loader2 className="w-8 h-8 mb-3 text-blue-500 animate-spin" />
                        <p className="text-blue-600 font-medium">Extracting requirements...</p>
                      </>
                    )}
                  </motion.div>
                )}

                {(gateAState === 'review' || gateAState === 'confirming') && (
                  <motion.div 
                    key="review"
                    initial={{ opacity: 0, height: 0 }}
                    animate={{ opacity: 1, height: 'auto' }}
                    exit={{ opacity: 0, height: 0 }}
                    className="p-6 bg-white space-y-8"
                  >
                    <div className="grid grid-cols-2 gap-6">
                      <div>
                        <label className="block text-sm font-medium text-gray-700 mb-1">Role Archetype</label>
                        <select value={roleArchetype} onChange={e => setRoleArchetype(e.target.value)} className="w-full px-3 py-2 border border-gray-300 rounded-md text-sm focus:ring-2 focus:ring-blue-500 focus:border-transparent">
                          {['Engineering', 'Product', 'Data', 'Design', 'Operations', 'Leadership', 'Other'].map(opt => <option key={opt}>{opt}</option>)}
                        </select>
                      </div>
                      <div>
                        <label className="block text-sm font-medium text-gray-700 mb-1">Seniority</label>
                        <select value={seniority} onChange={e => setSeniority(e.target.value)} className="w-full px-3 py-2 border border-gray-300 rounded-md text-sm focus:ring-2 focus:ring-blue-500 focus:border-transparent">
                          {['Junior', 'Mid-level', 'Senior', 'Staff', 'Principal', 'Director', 'VP', 'C-level'].map(opt => <option key={opt}>{opt}</option>)}
                        </select>
                      </div>
                    </div>

                    <div className="grid grid-cols-2 gap-8">
                      <div>
                        <div className="flex items-center justify-between mb-3">
                          <h4 className="text-sm font-medium text-gray-900">Must-Haves</h4>
                          <button onClick={() => setShowAddMustHave(true)} className="text-xs text-blue-600 font-medium hover:text-blue-700 flex items-center gap-1">+ Add</button>
                        </div>
                        <div className="space-y-2">
                          {mustHaves.map((item, i) => (
                            <div key={i} className="flex items-center justify-between group">
                              <label className="flex items-center gap-2 cursor-pointer">
                                <input type="checkbox" checked={item.checked} onChange={() => {
                                  const newArr = [...mustHaves];
                                  newArr[i].checked = !newArr[i].checked;
                                  setMustHaves(newArr);
                                }} className="rounded border-gray-300 text-blue-600 focus:ring-blue-500" />
                                <span className={cn("text-sm", item.checked ? "text-gray-900" : "text-gray-500")}>{item.text}</span>
                              </label>
                              <button onClick={() => setMustHaves(mustHaves.filter((_, idx) => idx !== i))} className="opacity-0 group-hover:opacity-100 text-gray-400 hover:text-red-500 transition-opacity">
                                <X className="w-4 h-4" />
                              </button>
                            </div>
                          ))}
                          {showAddMustHave && (
                            <div className="flex items-center gap-2 mt-2">
                              <input type="text" autoFocus value={newMustHave} onChange={e => setNewMustHave(e.target.value)} onKeyDown={e => {
                                if (e.key === 'Enter' && newMustHave) {
                                  setMustHaves([...mustHaves, { text: newMustHave, checked: true }]);
                                  setNewMustHave('');
                                  setShowAddMustHave(false);
                                } else if (e.key === 'Escape') setShowAddMustHave(false);
                              }} className="flex-1 px-2 py-1 text-sm border border-blue-300 rounded focus:outline-none focus:ring-2 focus:ring-blue-500" placeholder="Type and press Enter" />
                            </div>
                          )}
                        </div>
                      </div>

                      <div>
                        <div className="flex items-center justify-between mb-3">
                          <h4 className="text-sm font-medium text-gray-900">Nice-to-Haves</h4>
                          <button onClick={() => setShowAddNiceToHave(true)} className="text-xs text-blue-600 font-medium hover:text-blue-700 flex items-center gap-1">+ Add</button>
                        </div>
                        <div className="space-y-2">
                          {niceToHaves.map((item, i) => (
                            <div key={i} className="flex items-center justify-between group pl-6">
                              <span className="text-sm text-gray-700">{item}</span>
                              <button onClick={() => setNiceToHaves(niceToHaves.filter((_, idx) => idx !== i))} className="opacity-0 group-hover:opacity-100 text-gray-400 hover:text-red-500 transition-opacity">
                                <X className="w-4 h-4" />
                              </button>
                            </div>
                          ))}
                          {showAddNiceToHave && (
                            <div className="flex items-center gap-2 mt-2 pl-6">
                              <input type="text" autoFocus value={newNiceToHave} onChange={e => setNewNiceToHave(e.target.value)} onKeyDown={e => {
                                if (e.key === 'Enter' && newNiceToHave) {
                                  setNiceToHaves([...niceToHaves, newNiceToHave]);
                                  setNewNiceToHave('');
                                  setShowAddNiceToHave(false);
                                } else if (e.key === 'Escape') setShowAddNiceToHave(false);
                              }} className="flex-1 px-2 py-1 text-sm border border-blue-300 rounded focus:outline-none focus:ring-2 focus:ring-blue-500" placeholder="Type and press Enter" />
                            </div>
                          )}
                        </div>
                      </div>
                    </div>

                    <div className="border-t border-gray-100 pt-6">
                      <h4 className="text-sm font-medium text-gray-900 mb-3">Keywords</h4>
                      <div className="flex flex-wrap gap-2">
                        {keywords.map((kw, i) => (
                          <span key={i} className="inline-flex items-center gap-1 px-2.5 py-1 rounded-md bg-gray-100 text-gray-700 text-sm border border-gray-200">
                            {kw}
                            <button onClick={() => setKeywords(keywords.filter((_, idx) => idx !== i))} className="text-gray-400 hover:text-gray-600"><X className="w-3 h-3" /></button>
                          </span>
                        ))}
                        {showAddKeyword ? (
                          <input type="text" autoFocus value={newKeyword} onChange={e => setNewKeyword(e.target.value)} onKeyDown={e => {
                            if (e.key === 'Enter' && newKeyword) {
                              setKeywords([...keywords, newKeyword]);
                              setNewKeyword('');
                              setShowAddKeyword(false);
                            } else if (e.key === 'Escape') setShowAddKeyword(false);
                          }} className="w-32 px-2 py-1 text-sm border border-blue-300 rounded focus:outline-none focus:ring-2 focus:ring-blue-500" placeholder="Keyword..." />
                        ) : (
                          <button onClick={() => setShowAddKeyword(true)} className="inline-flex items-center justify-center w-7 h-7 rounded-md bg-gray-50 text-gray-500 border border-dashed border-gray-300 hover:bg-gray-100 hover:text-gray-700 transition-colors">
                            <Plus className="w-4 h-4" />
                          </button>
                        )}
                      </div>
                    </div>

                    <div className="border-t border-gray-100 pt-6">
                      <div className="flex items-center justify-between mb-4">
                        <h4 className="text-sm font-medium text-gray-900">Rubric Weights</h4>
                        <span className={cn("text-xs font-medium", isWeightValid ? "text-gray-500" : "text-red-500")}>
                          {isWeightValid ? "(must sum to 1.0)" : "Weights must sum to 1.0"}
                        </span>
                      </div>
                      <div className="space-y-4 max-w-md">
                        {[
                          { key: 'keyword', label: 'Keyword Coverage' },
                          { key: 'domain', label: 'Domain Fit' },
                          { key: 'impact', label: 'Impact' },
                          { key: 'leadership', label: 'Leadership' }
                        ].map(({ key, label }) => (
                          <div key={key} className="flex items-center gap-4">
                            <span className="w-32 text-sm text-gray-600">{label}</span>
                            <input 
                              type="range" 
                              min="0" max="1" step="0.05" 
                              value={weights[key as keyof typeof weights]}
                              onChange={e => handleWeightChange(key as keyof typeof weights, parseFloat(e.target.value))}
                              className="flex-1 h-2 bg-gray-200 rounded-lg appearance-none cursor-pointer accent-blue-600"
                            />
                            <span className="w-12 text-right text-sm font-mono text-gray-700">{weights[key as keyof typeof weights].toFixed(2)}</span>
                          </div>
                        ))}
                      </div>
                    </div>

                    <div className="border-t border-gray-100 pt-6">
                      <h4 className="text-sm font-medium text-gray-900 mb-2">Company Context</h4>
                      <textarea 
                        rows={3}
                        value={companyContext}
                        onChange={e => setCompanyContext(e.target.value)}
                        className="w-full px-3 py-2 border border-gray-300 rounded-md text-sm focus:ring-2 focus:ring-blue-500 focus:border-transparent resize-none"
                      />
                    </div>

                    <div className="pt-4 flex justify-end">
                      <button 
                        data-testid="gate-a-confirm"
                        onClick={handleConfirmClick}
                        disabled={!isWeightValid || gateAState === 'confirming'}
                        className="px-6 py-2 bg-blue-600 hover:bg-blue-700 text-white font-medium rounded-md transition-colors disabled:opacity-50 disabled:cursor-not-allowed flex items-center gap-2 min-w-[160px] justify-center"
                      >
                        {gateAState === 'confirming' ? <><Loader2 className="w-4 h-4 animate-spin" /> Confirming...</> : 'Confirm Analysis'}
                      </button>
                    </div>
                  </motion.div>
                )}

                {gateAState === 'confirmed' && (
                  <motion.div 
                    key="confirmed"
                    initial={{ opacity: 0, height: 0 }}
                    animate={{ opacity: 1, height: 'auto' }}
                    exit={{ opacity: 0, height: 0 }}
                    className="px-6 py-4 bg-white text-sm text-gray-600"
                  >
                    {roleArchetype} · {seniority} · {mustHaves.length} must-haves · {keywords.length} keywords
                  </motion.div>
                )}
              </AnimatePresence>
            </div>

            {/* Gate B */}
            <div data-testid="gate-b" data-state={gateAState === 'confirmed' ? gateBState === 'locked' ? 'ready' : gateBState : 'locked'} className={cn("border rounded-lg overflow-hidden transition-all duration-300", gateAState === 'confirmed' ? "border-gray-200 opacity-100" : "border-gray-200 opacity-50 pointer-events-none")}>
              <div className="bg-gray-50 px-6 py-4 border-b border-gray-200 flex items-center justify-between">
                <div className="flex items-center gap-3">
                  <h3 className={cn("font-semibold", gateAState === 'confirmed' ? "text-gray-900" : "text-gray-500")}>Atom Selection (Gate B)</h3>
                  {gateBState === 'generating' && (
                    <span className="bg-blue-100 text-blue-700 text-xs font-medium px-2 py-0.5 rounded-full flex items-center gap-1">
                      <Loader2 className="w-3 h-3 animate-spin" /> Running
                    </span>
                  )}
                  {gateBState === 'confirmed' && (
                    <span className="text-emerald-600 flex items-center gap-1 text-sm font-medium">
                      <CheckCircle2 className="w-4 h-4" /> Confirmed
                    </span>
                  )}
                </div>
                <div className="flex items-center gap-2">
                  {gateBState === 'ready' && (
                    <button data-testid="gate-b-generate" onClick={handleGateBGenerate} className="px-4 py-1.5 bg-blue-600 hover:bg-blue-700 text-white text-sm font-medium rounded-md transition-colors">
                      Generate
                    </button>
                  )}
                  {gateBState === 'generating' && (
                    <button disabled className="px-4 py-1.5 bg-blue-600 text-white text-sm font-medium rounded-md flex items-center gap-2 opacity-80 cursor-not-allowed">
                      <Loader2 className="w-4 h-4 animate-spin" /> Retrieving atoms...
                    </button>
                  )}
                  {gateBState === 'populated' && (
                    <>
                      <button data-testid="gate-b-reset" onClick={handleGateBReset} className="px-3 py-1.5 text-gray-600 hover:bg-gray-200 bg-gray-100 text-sm font-medium rounded-md transition-colors">
                        Reset
                      </button>
                      <button data-testid="gate-b-confirm" onClick={handleGateBConfirm} className="px-4 py-1.5 bg-blue-600 hover:bg-blue-700 text-white text-sm font-medium rounded-md transition-colors min-w-[140px] flex justify-center">
                        Confirm Selection
                      </button>
                    </>
                  )}
                  {gateBState === 'confirming' && (
                    <button disabled className="px-4 py-1.5 bg-blue-600 text-white text-sm font-medium rounded-md flex items-center gap-2 opacity-80 cursor-not-allowed min-w-[140px] justify-center">
                      <Loader2 className="w-4 h-4 animate-spin" /> Confirming...
                    </button>
                  )}
                  {gateBState === 'confirmed' && (
                    <button onClick={() => setGateBState('populated')} className="px-3 py-1.5 text-gray-600 hover:bg-gray-200 bg-gray-100 text-sm font-medium rounded-md transition-colors">
                      Edit
                    </button>
                  )}
                </div>
              </div>

              <AnimatePresence mode="wait">
                {(gateBState === 'locked' || gateBState === 'ready' || gateBState === 'generating') && (
                  <motion.div 
                    key="empty"
                    initial={{ opacity: 0, height: 0 }}
                    animate={{ opacity: 1, height: 'auto' }}
                    exit={{ opacity: 0, height: 0 }}
                    className="p-8 flex items-center justify-center text-gray-400 bg-white"
                  >
                    <p>
                      {gateBState === 'locked' ? "Complete analysis first" :
                       gateBState === 'ready' ? "Ready to generate" :
                       "Retrieving atoms..."}
                    </p>
                  </motion.div>
                )}

                {(gateBState === 'populated' || gateBState === 'confirming') && (
                  <motion.div 
                    key="populated"
                    initial={{ opacity: 0, height: 0 }}
                    animate={{ opacity: 1, height: 'auto' }}
                    exit={{ opacity: 0, height: 0 }}
                    className="bg-white"
                  >
                    <div className="p-6 border-b border-gray-100">
                      <div className="flex items-center justify-between mb-4">
                        <div className="text-sm text-gray-600">
                          <span className="font-semibold text-gray-900">{selectedCount} selected</span> of {totalCandidates} candidates
                        </div>
                        <div className="text-sm flex items-center gap-4">
                          <span className="text-gray-500">Must-have coverage:</span>
                          <div className="flex items-center gap-3">
                            {activeMustHaves.map(mh => {
                              const isCovered = atoms.some(a => a.checked && a.covers.includes(mh.text.toLowerCase()));
                              return (
                                <span key={mh.text} className={cn("flex items-center gap-1", isCovered ? "text-emerald-600" : "text-gray-400")}>
                                  {mh.text} {isCovered ? '✓' : '✗'}
                                </span>
                              );
                            })}
                          </div>
                        </div>
                      </div>
                      <div className="flex items-center gap-3">
                        <div className="flex-1 h-2 bg-gray-100 rounded-full overflow-hidden">
                          <div 
                            className={cn("h-full transition-all duration-500", 
                              coverageRatio === 1 ? "bg-emerald-500" : 
                              coverageRatio > 0 ? "bg-amber-500" : "bg-red-500"
                            )}
                            style={{ width: `${coverageRatio * 100}%` }}
                          />
                        </div>
                        <div className="text-sm font-medium text-gray-700 w-16 text-right">
                          {Math.round(coverageRatio * 100)}% <span className="text-gray-400 font-normal">({coveredMustHaves.length}/{activeMustHaves.length})</span>
                        </div>
                      </div>
                    </div>
                    <div className="overflow-x-auto">
                      <table className="w-full text-sm text-left">
                        <thead className="text-xs text-gray-500 bg-gray-50/50 uppercase">
                          <tr>
                            <th className="px-4 py-3 w-12"></th>
                            <th className="px-4 py-3 w-12">#</th>
                            <th className="px-4 py-3 w-20">Score</th>
                            <th className="px-4 py-3 w-32">Type</th>
                            <th className="px-4 py-3">Text preview</th>
                          </tr>
                        </thead>
                        <tbody className="divide-y divide-gray-100">
                          {atoms.map((atom, idx) => (
                            <tr key={atom.id} className={cn("hover:bg-gray-50 transition-colors", !atom.checked && "opacity-50")}>
                              <td className="px-4 py-3">
                                <input 
                                  type="checkbox" 
                                  checked={atom.checked}
                                  onChange={() => {
                                    setAtoms(atoms.map(a => a.id === atom.id ? { ...a, checked: !a.checked } : a));
                                  }}
                                  className="rounded border-gray-300 text-blue-600 focus:ring-blue-500"
                                />
                              </td>
                              <td className="px-4 py-3 text-gray-500">{idx + 1}</td>
                              <td className="px-4 py-3 font-mono text-gray-600">{atom.score.toFixed(2)}</td>
                              <td className="px-4 py-3">
                                <span className={cn("px-2 py-1 text-[10px] font-medium rounded-full uppercase tracking-wider", 
                                  atom.type === 'achievement' ? "bg-blue-100 text-blue-700" :
                                  atom.type === 'skill_evidence' ? "bg-purple-100 text-purple-700" :
                                  atom.type === 'project' ? "bg-teal-100 text-teal-700" :
                                  atom.type === 'leadership' ? "bg-amber-100 text-amber-700" :
                                  atom.type === 'responsibility' ? "bg-gray-100 text-gray-700" :
                                  "bg-green-100 text-green-700"
                                )}>
                                  {atom.type.replace('_', ' ')}
                                </span>
                              </td>
                              <td className="px-4 py-3 text-gray-900 truncate max-w-[400px]">
                                {atom.text}
                              </td>
                            </tr>
                          ))}
                          <tr>
                            <td colSpan={5} className="px-4 py-4 text-center text-gray-400 text-xs">
                              · · · (6 more below)
                            </td>
                          </tr>
                        </tbody>
                      </table>
                    </div>
                  </motion.div>
                )}

                {gateBState === 'confirmed' && (
                  <motion.div 
                    key="confirmed"
                    initial={{ opacity: 0, height: 0 }}
                    animate={{ opacity: 1, height: 'auto' }}
                    exit={{ opacity: 0, height: 0 }}
                    className="px-6 py-4 bg-white text-sm text-gray-600"
                  >
                    {selectedCount} atoms selected · {coveredMustHaves.length}/{activeMustHaves.length} must-haves covered
                  </motion.div>
                )}
              </AnimatePresence>
            </div>

            {/* Gate C */}
            <div data-testid="gate-c" data-state={gateBState === 'confirmed' ? gateCState === 'locked' ? 'generating' : gateCState : 'locked'} className={cn("border rounded-lg overflow-hidden transition-all duration-300", gateBState === 'confirmed' ? "border-gray-200 opacity-100" : "border-gray-200 opacity-50 pointer-events-none")}>
              <div className="bg-gray-50 px-6 py-4 border-b border-gray-200 flex items-center justify-between">
                <h3 className={cn("font-semibold", gateBState === 'confirmed' ? "text-gray-900" : "text-gray-500")}>Generation (Gate C)</h3>
                <div className="flex items-center gap-2">
                  {gateCState === 'generating' && (
                    <button disabled className="px-4 py-1.5 bg-blue-600 text-white text-sm font-medium rounded-md flex items-center gap-2 opacity-80 cursor-not-allowed">
                      <Loader2 className="w-4 h-4 animate-spin" /> Generating...
                    </button>
                  )}
                  {(gateCState === 'populated' || gateCState === 'rendering' || gateCState === 'rendered') && (
                    <button onClick={handleGateCRegenerate} className="px-3 py-1.5 text-gray-600 hover:bg-gray-200 bg-gray-100 text-sm font-medium rounded-md transition-colors">
                      Re-generate
                    </button>
                  )}
                </div>
              </div>

              <AnimatePresence mode="wait">
                {(gateCState === 'locked' || gateCState === 'generating') && (
                  <motion.div 
                    key="empty"
                    initial={{ opacity: 0, height: 0 }}
                    animate={{ opacity: 1, height: 'auto' }}
                    exit={{ opacity: 0, height: 0 }}
                    className="p-8 flex items-center justify-center text-gray-400 bg-white"
                  >
                    <p>
                      {gateCState === 'locked' ? "Complete atom selection first" :
                       "Composition simulation running..."}
                    </p>
                  </motion.div>
                )}

                {(gateCState === 'populated' || gateCState === 'rendering' || gateCState === 'rendered') && (
                  <motion.div 
                    key="populated"
                    initial={{ opacity: 0, height: 0 }}
                    animate={{ opacity: 1, height: 'auto' }}
                    exit={{ opacity: 0, height: 0 }}
                    className="bg-white"
                  >
                    {/* Lint Dashboard */}
                    <div className="p-6 border-b border-gray-100">
                      <div className="flex items-center gap-3 mb-6">
                        <div className="bg-emerald-100 text-emerald-700 px-3 py-1 rounded-md font-bold tracking-wider text-sm flex items-center gap-1">
                          <CheckCircle2 className="w-4 h-4" /> LINT: PASS
                        </div>
                      </div>
                      
                      <div className="space-y-4">
                        {/* Keyword Coverage */}
                        <div>
                          <div className="flex items-center justify-between text-sm mb-1">
                            <span className="text-gray-700 font-medium">Keyword Coverage</span>
                            <div className="flex items-center gap-2">
                              <span className="text-emerald-600 font-semibold">78% ✓</span>
                              <span className="text-gray-400 text-xs">threshold: 70%</span>
                            </div>
                          </div>
                          <div className="h-2 bg-gray-100 rounded-full overflow-hidden">
                            <div className="h-full bg-emerald-500" style={{ width: '78%' }} />
                          </div>
                        </div>
                        
                        {/* Quantification */}
                        <div>
                          <div className="flex items-center justify-between text-sm mb-1">
                            <span className="text-gray-700 font-medium">Quantification</span>
                            <div className="flex items-center gap-2">
                              <span className="text-emerald-600 font-semibold">62% ✓</span>
                              <span className="text-gray-400 text-xs">threshold: 50%</span>
                            </div>
                          </div>
                          <div className="h-2 bg-gray-100 rounded-full overflow-hidden">
                            <div className="h-full bg-emerald-500" style={{ width: '62%' }} />
                          </div>
                        </div>
                        
                        {/* Readability Grade */}
                        <div>
                          <div className="flex items-center justify-between text-sm mb-1">
                            <span className="text-gray-700 font-medium">Readability Grade</span>
                            <div className="flex items-center gap-2">
                              <span className="text-emerald-600 font-semibold">11.2 ✓</span>
                              <span className="text-gray-400 text-xs">max grade: 14.0</span>
                            </div>
                          </div>
                          <div className="h-2 bg-gray-100 rounded-full overflow-hidden">
                            <div className="h-full bg-emerald-500" style={{ width: `${(11.2 / 14) * 100}%` }} />
                          </div>
                        </div>
                        
                        {/* Resume Length */}
                        <div>
                          <div className="flex items-center justify-between text-sm mb-1">
                            <span className="text-gray-700 font-medium">Resume Length</span>
                            <div className="flex items-center gap-2">
                              <span className="text-emerald-600 font-semibold">1 page ✓</span>
                              <span className="text-gray-400 text-xs">max: 1 page</span>
                            </div>
                          </div>
                          <div className="h-2 bg-gray-100 rounded-full overflow-hidden">
                            <div className="h-full bg-emerald-500" style={{ width: '100%' }} />
                          </div>
                        </div>
                      </div>
                    </div>

                    {/* Document Previews */}
                    <div className="p-6 bg-gray-50 border-b border-gray-100">
                      <div className="grid grid-cols-2 gap-6">
                        {/* Resume */}
                        <div>
                          <h4 className="text-sm font-medium text-gray-700 mb-3 flex items-center gap-2">
                            Resume
                          </h4>
                          <div className="bg-white rounded shadow-sm border border-gray-200 aspect-[8.5/11] p-6 relative overflow-hidden mb-3">
                            <div className="text-[10px] leading-relaxed text-gray-800 font-serif">
                              <div className="text-center mb-4">
                                <div className="text-sm font-bold tracking-widest uppercase">Alberto Becerra</div>
                                <div className="text-gray-500">Senior Software Engineer</div>
                                <div className="text-gray-400">Distributed Systems · Backend · Platform</div>
                              </div>
                              <div className="font-bold border-b border-gray-300 pb-1 mb-2">EXPERIENCE</div>
                              <div className="flex justify-between font-bold mb-1">
                                <span>Acme Corp</span>
                                <span>2022–2024</span>
                              </div>
                              <div className="italic mb-2">Senior Engineer</div>
                              <ul className="list-disc pl-4 space-y-1 text-gray-600">
                                <li>Led migration of 3 legacy systems to microservices architecture, reducing deployment time by 60%</li>
                                <li>Designed high-availability APIs serving 10M+ requests/day</li>
                                <li>Reduced infrastructure costs 35% via distributed caching</li>
                              </ul>
                            </div>
                            <div className="absolute bottom-0 left-0 right-0 h-24 bg-gradient-to-t from-white to-transparent" />
                          </div>
                          <button 
                            onClick={() => handleDownload('resume')}
                            disabled={downloadState.resume !== 'idle'}
                            className="w-full py-2 border border-gray-300 rounded-md text-sm font-medium text-gray-700 hover:bg-gray-50 transition-colors disabled:opacity-50 disabled:cursor-not-allowed"
                          >
                            {downloadState.resume === 'preparing' ? 'Preparing...' : 
                             downloadState.resume === 'downloaded' ? 'Downloaded ✓' : 
                             'Download PDF'}
                          </button>
                        </div>

                        {/* Cover Letter */}
                        <div>
                          <h4 className="text-sm font-medium text-gray-700 mb-3 flex items-center gap-2">
                            Cover Letter
                          </h4>
                          <div className="bg-white rounded shadow-sm border border-gray-200 aspect-[8.5/11] p-6 relative overflow-hidden mb-3">
                            <div className="text-[10px] leading-relaxed text-gray-800 font-serif">
                              <p className="mb-4">Dear Hiring Team,</p>
                              <p className="mb-4">
                                I'm excited to apply for the Senior Backend Engineer role at Stripe. 
                                My experience building distributed systems at scale — including 
                                migrating 3 legacy monoliths to microservices and maintaining APIs 
                                at 10M+ req/day — aligns directly with your infrastructure challenges.
                              </p>
                            </div>
                            <div className="absolute bottom-0 left-0 right-0 h-24 bg-gradient-to-t from-white to-transparent" />
                          </div>
                          <button 
                            onClick={() => handleDownload('coverLetter')}
                            disabled={downloadState.coverLetter !== 'idle'}
                            className="w-full py-2 border border-gray-300 rounded-md text-sm font-medium text-gray-700 hover:bg-gray-50 transition-colors disabled:opacity-50 disabled:cursor-not-allowed"
                          >
                            {downloadState.coverLetter === 'preparing' ? 'Preparing...' : 
                             downloadState.coverLetter === 'downloaded' ? 'Downloaded ✓' : 
                             'Download PDF'}
                          </button>
                        </div>
                      </div>
                    </div>

                    <div className="p-6 flex justify-end">
                      {gateCState === 'rendered' ? (
                        <button disabled className="px-6 py-2 bg-emerald-50 text-emerald-600 border border-emerald-200 font-medium rounded-md flex items-center gap-2 min-w-[160px] justify-center">
                          <CheckCircle2 className="w-4 h-4" /> Rendered
                        </button>
                      ) : (
                        <button 
                          data-testid="gate-c-render"
                          onClick={handleGateCRender}
                          disabled={gateCState === 'rendering'}
                          className="px-6 py-2 bg-blue-600 hover:bg-blue-700 text-white font-medium rounded-md transition-colors disabled:opacity-80 disabled:cursor-not-allowed flex items-center gap-2 min-w-[160px] justify-center"
                        >
                          {gateCState === 'rendering' ? <><Loader2 className="w-4 h-4 animate-spin" /> Rendering...</> : 'Render PDFs'}
                        </button>
                      )}
                    </div>
                  </motion.div>
                )}
              </AnimatePresence>
            </div>
          </div>
        </div>
      </div>
    </motion.div>
  );
}
