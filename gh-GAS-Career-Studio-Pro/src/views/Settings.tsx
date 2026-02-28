import React, { useState, useEffect } from 'react';
import { motion, AnimatePresence } from 'motion/react';
import { Info, CheckCircle2, Loader2 } from 'lucide-react';
import { cn } from '../lib/utils';

export default function Settings() {
  const [provider, setProvider] = useState('claude_cli');
  const [model, setModel] = useState('claude-sonnet-4-6');
  const [extendedThinking, setExtendedThinking] = useState(false);
  const [maxTokens, setMaxTokens] = useState('8192');
  
  const [savedState, setSavedState] = useState({
    provider: 'claude_cli',
    model: 'claude-sonnet-4-6',
    extendedThinking: false,
    maxTokens: '8192'
  });
  
  const [hasChanges, setHasChanges] = useState(false);
  const [saveStatus, setSaveStatus] = useState<'idle' | 'saving' | 'saved'>('idle');

  const isOpus = model === 'claude-opus-4-6';

  useEffect(() => {
    if (!isOpus && extendedThinking) {
      setExtendedThinking(false);
    }
  }, [model, isOpus, extendedThinking]);

  useEffect(() => {
    const isChanged = 
      provider !== savedState.provider || 
      model !== savedState.model || 
      extendedThinking !== savedState.extendedThinking || 
      maxTokens !== savedState.maxTokens;
    setHasChanges(isChanged);
  }, [provider, model, extendedThinking, maxTokens, savedState]);

  useEffect(() => {
    window.__appState = {
      ...(window.__appState || {}),
      selectedModel: model,
      extendedThinking: extendedThinking,
    };
  }, [model, extendedThinking]);

  const handleSave = () => {
    setSaveStatus('saving');
    setTimeout(() => {
      setSaveStatus('saved');
      setSavedState({ provider, model, extendedThinking, maxTokens });
      setTimeout(() => {
        setSaveStatus('idle');
      }, 1000);
    }, 1000);
  };

  return (
    <motion.div 
      initial={{ opacity: 0 }}
      animate={{ opacity: 1 }}
      exit={{ opacity: 0 }}
      transition={{ duration: 0.2 }}
      className="p-8 max-w-3xl mx-auto space-y-8"
    >
      <div className="flex items-center justify-between">
        <h1 className="text-2xl font-semibold text-gray-900">Settings</h1>
      </div>

      <div className="bg-blue-50 border border-blue-200 rounded-lg p-4 flex items-start gap-3">
        <Info className="w-5 h-5 text-blue-500 mt-0.5 shrink-0" />
        <p className="text-sm text-blue-800">
          Most settings are read-only. Intelligence Provider settings can be changed and take effect on the next pipeline run.
        </p>
      </div>

      <div className="space-y-8">
        {/* Server Section */}
        <section>
          <h2 className="text-lg font-medium text-gray-900 mb-4">Server</h2>
          <div className="bg-white border border-gray-200 rounded-lg divide-y divide-gray-100">
            <div className="px-6 py-4 flex items-center justify-between">
              <span className="text-sm font-medium text-gray-700">Status</span>
              <div className="flex items-center gap-2">
                <div className="w-2 h-2 rounded-full bg-emerald-500" />
                <span className="text-sm text-gray-600">Server Online</span>
              </div>
            </div>
            <div className="px-6 py-4 flex items-center justify-between">
              <span className="text-sm font-medium text-gray-700">Port</span>
              <span className="text-sm font-mono text-gray-600">8099</span>
            </div>
            <div className="px-6 py-4 flex items-center justify-between">
              <span className="text-sm font-medium text-gray-700">DB Migrations</span>
              <span className="text-sm text-gray-600">16 applied</span>
            </div>
          </div>
        </section>

        {/* Paths Section */}
        <section>
          <h2 className="text-lg font-medium text-gray-900 mb-4">Paths</h2>
          <div className="bg-white border border-gray-200 rounded-lg divide-y divide-gray-100">
            <div className="px-6 py-4 flex items-center justify-between">
              <span className="text-sm font-medium text-gray-700">Database</span>
              <span className="text-sm font-mono text-gray-500 bg-gray-50 px-2 py-1 rounded border border-gray-200">./data/pipeline.db</span>
            </div>
            <div className="px-6 py-4 flex items-center justify-between">
              <span className="text-sm font-medium text-gray-700">Inbox</span>
              <span className="text-sm font-mono text-gray-500 bg-gray-50 px-2 py-1 rounded border border-gray-200">./user_docs/</span>
            </div>
            <div className="px-6 py-4 flex items-center justify-between">
              <span className="text-sm font-medium text-gray-700">Delivery</span>
              <span className="text-sm font-mono text-gray-500 bg-gray-50 px-2 py-1 rounded border border-gray-200">./output/</span>
            </div>
          </div>
        </section>

        {/* Thresholds Section */}
        <section className="opacity-60 pointer-events-none">
          <h2 className="text-lg font-medium text-gray-900 mb-4">Thresholds</h2>
          <div className="bg-white border border-gray-200 rounded-lg divide-y divide-gray-100">
            <div className="px-6 py-4 flex items-center justify-between">
              <span className="text-sm font-medium text-gray-700">Keyword Coverage Threshold</span>
              <input type="number" value="0.70" disabled className="w-24 text-right px-3 py-1.5 bg-gray-50 border border-gray-200 rounded text-sm text-gray-500" />
            </div>
            <div className="px-6 py-4 flex items-center justify-between">
              <span className="text-sm font-medium text-gray-700">Quantification Rate Threshold</span>
              <input type="number" value="0.50" disabled className="w-24 text-right px-3 py-1.5 bg-gray-50 border border-gray-200 rounded text-sm text-gray-500" />
            </div>
            <div className="px-6 py-4 flex items-center justify-between">
              <span className="text-sm font-medium text-gray-700">Readability Max Grade</span>
              <input type="number" value="14.0" disabled className="w-24 text-right px-3 py-1.5 bg-gray-50 border border-gray-200 rounded text-sm text-gray-500" />
            </div>
            <div className="px-6 py-4 flex items-center justify-between">
              <span className="text-sm font-medium text-gray-700">Max Resume Pages</span>
              <input type="number" value="1" disabled className="w-24 text-right px-3 py-1.5 bg-gray-50 border border-gray-200 rounded text-sm text-gray-500" />
            </div>
            <div className="px-6 py-4 flex items-center justify-between">
              <span className="text-sm font-medium text-gray-700">Max Cover Letter Pages</span>
              <input type="number" value="1" disabled className="w-24 text-right px-3 py-1.5 bg-gray-50 border border-gray-200 rounded text-sm text-gray-500" />
            </div>
          </div>
        </section>

        {/* LLM Section */}
        <section className="opacity-60 pointer-events-none">
          <h2 className="text-lg font-medium text-gray-900 mb-4">LLM Configuration</h2>
          <div className="bg-white border border-gray-200 rounded-lg divide-y divide-gray-100">
            <div className="px-6 py-4 flex items-center justify-between">
              <span className="text-sm font-medium text-gray-700">Cache Enabled</span>
              <div className="w-10 h-5 bg-blue-500 rounded-full relative">
                <div className="absolute right-1 top-1 w-3 h-3 bg-white rounded-full" />
              </div>
            </div>
            <div className="px-6 py-4 flex items-center justify-between">
              <span className="text-sm font-medium text-gray-700">Warm Index</span>
              <div className="w-10 h-5 bg-blue-500 rounded-full relative">
                <div className="absolute right-1 top-1 w-3 h-3 bg-white rounded-full" />
              </div>
            </div>
            <div className="px-6 py-4 flex items-center justify-between">
              <span className="text-sm font-medium text-gray-700">Max Workers</span>
              <input type="number" value="2" disabled className="w-24 text-right px-3 py-1.5 bg-gray-50 border border-gray-200 rounded text-sm text-gray-500" />
            </div>
          </div>
        </section>

        {/* Intelligence Provider Section */}
        <section>
          <h2 className="text-lg font-medium text-gray-900 mb-4">Intelligence Provider</h2>
          <div className="bg-white border border-gray-200 rounded-lg divide-y divide-gray-100">
            
            <div className="px-6 py-4 flex items-center justify-between">
              <div>
                <span className="block text-sm font-medium text-gray-700">Provider</span>
                <span className="block text-xs text-gray-500 mt-0.5">The method used to invoke the AI model.</span>
              </div>
              <select 
                value={provider}
                onChange={(e) => setProvider(e.target.value)}
                className="w-48 px-3 py-1.5 bg-white border border-gray-300 rounded text-sm text-gray-700 focus:outline-none focus:ring-2 focus:ring-blue-500"
              >
                <option value="claude_cli">Claude CLI</option>
              </select>
            </div>

            <div className="px-6 py-4 flex items-center justify-between">
              <div>
                <span className="block text-sm font-medium text-gray-700">Model</span>
                <span className="block text-xs text-gray-500 mt-0.5">The Claude model used for all pipeline operations.</span>
              </div>
              <select 
                data-testid="model-select"
                value={model}
                onChange={(e) => setModel(e.target.value)}
                className="w-48 px-3 py-1.5 bg-white border border-gray-300 rounded text-sm text-gray-700 focus:outline-none focus:ring-2 focus:ring-blue-500"
              >
                <option value="claude-opus-4-6">Claude Opus 4.6</option>
                <option value="claude-sonnet-4-6">Claude Sonnet 4.6</option>
                <option value="claude-haiku-4-5">Claude Haiku 4.5</option>
              </select>
            </div>

            <div className="px-6 py-4 flex items-center justify-between">
              <div>
                <span className="block text-sm font-medium text-gray-700">Extended Thinking</span>
                <span className="block text-xs text-gray-500 mt-0.5">Enable deeper reasoning for analysis and composition. Supported on Opus models only.</span>
              </div>
              <div 
                className="relative flex items-center"
                title={!isOpus ? "Extended thinking requires Opus 4.6" : ""}
              >
                <button
                  data-testid="extended-thinking-toggle"
                  type="button"
                  disabled={!isOpus}
                  onClick={() => setExtendedThinking(!extendedThinking)}
                  className={cn(
                    "w-10 h-5 rounded-full relative transition-colors focus:outline-none focus:ring-2 focus:ring-blue-500 focus:ring-offset-2",
                    extendedThinking ? "bg-blue-500" : "bg-gray-200",
                    !isOpus && "opacity-50 cursor-not-allowed"
                  )}
                >
                  <span 
                    className={cn(
                      "absolute top-0.5 left-0.5 w-4 h-4 bg-white rounded-full transition-transform shadow-sm",
                      extendedThinking ? "translate-x-5" : "translate-x-0"
                    )} 
                  />
                </button>
              </div>
            </div>

            <div className="px-6 py-4 flex items-center justify-between">
              <div>
                <span className="block text-sm font-medium text-gray-700">Max Tokens</span>
                <span className="block text-xs text-gray-500 mt-0.5">Maximum tokens per LLM response.</span>
              </div>
              <input 
                type="number" 
                value={maxTokens}
                onChange={(e) => setMaxTokens(e.target.value)}
                className="w-24 text-right px-3 py-1.5 bg-white border border-gray-300 rounded text-sm text-gray-700 focus:outline-none focus:ring-2 focus:ring-blue-500" 
              />
            </div>

          </div>
          
          <AnimatePresence>
            {hasChanges && (
              <motion.div 
                initial={{ opacity: 0, height: 0 }}
                animate={{ opacity: 1, height: 'auto' }}
                exit={{ opacity: 0, height: 0 }}
                className="mt-4 flex justify-end overflow-hidden"
              >
                <button
                  data-testid="settings-save"
                  onClick={handleSave}
                  disabled={saveStatus !== 'idle'}
                  className={cn(
                    "px-4 py-2 rounded-md text-sm font-medium text-white transition-colors flex items-center gap-2 min-w-[120px] justify-center",
                    saveStatus === 'saved' ? "bg-emerald-500 hover:bg-emerald-600" : "bg-blue-600 hover:bg-blue-700",
                    saveStatus !== 'idle' && "cursor-not-allowed"
                  )}
                >
                  {saveStatus === 'saving' && <><Loader2 className="w-4 h-4 animate-spin" /> Saving...</>}
                  {saveStatus === 'saved' && <><CheckCircle2 className="w-4 h-4" /> Saved</>}
                  {saveStatus === 'idle' && 'Save Changes'}
                </button>
              </motion.div>
            )}
          </AnimatePresence>
        </section>
      </div>
    </motion.div>
  );
}
