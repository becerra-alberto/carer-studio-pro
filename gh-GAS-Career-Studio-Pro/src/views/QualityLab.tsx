import React from 'react';
import { motion } from 'motion/react';
import { Play } from 'lucide-react';

export default function QualityLab() {
  return (
    <motion.div 
      initial={{ opacity: 0 }}
      animate={{ opacity: 1 }}
      exit={{ opacity: 0 }}
      transition={{ duration: 0.2 }}
      className="p-8 max-w-7xl mx-auto"
    >
      <div className="flex items-center justify-between mb-8">
        <h1 className="text-2xl font-semibold text-gray-900">Quality Lab</h1>
        <button className="flex items-center gap-2 px-4 py-2 border border-gray-300 text-gray-700 font-medium rounded-md hover:bg-gray-50 transition-colors">
          <Play className="w-4 h-4" /> Run Regression
        </button>
      </div>

      <div className="bg-white border border-gray-200 rounded-lg overflow-hidden">
        <div className="p-12 text-center border-b border-gray-200">
          <div className="w-12 h-12 bg-gray-100 rounded-full flex items-center justify-center mx-auto mb-4">
            <Play className="w-6 h-6 text-gray-400 ml-1" />
          </div>
          <h3 className="text-lg font-medium text-gray-900 mb-1">No regression runs yet</h3>
          <p className="text-gray-500">Click 'Run Regression' to validate your pipeline.</p>
        </div>
        
        <table className="w-full text-left text-sm opacity-50">
          <thead className="bg-gray-50 border-b border-gray-200">
            <tr>
              <th className="px-6 py-3 font-medium text-gray-500 uppercase tracking-wider text-xs">Run</th>
              <th className="px-6 py-3 font-medium text-gray-500 uppercase tracking-wider text-xs">Date</th>
              <th className="px-6 py-3 font-medium text-gray-500 uppercase tracking-wider text-xs">Mode</th>
              <th className="px-6 py-3 font-medium text-gray-500 uppercase tracking-wider text-xs">Fixtures</th>
              <th className="px-6 py-3 font-medium text-gray-500 uppercase tracking-wider text-xs">Status</th>
            </tr>
          </thead>
          <tbody className="divide-y divide-gray-100">
            <tr>
              <td colSpan={5} className="px-6 py-8 text-center text-gray-400">
                Data will appear here after your first run
              </td>
            </tr>
          </tbody>
        </table>
      </div>
    </motion.div>
  );
}
