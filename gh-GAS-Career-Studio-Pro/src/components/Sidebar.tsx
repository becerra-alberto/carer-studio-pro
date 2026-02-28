import React, { useEffect, useState } from 'react';
import { NavLink, useNavigate } from 'react-router-dom';
import { 
  LayoutDashboard, 
  GitBranch, 
  Atom, 
  FlaskConical, 
  Settings, 
  ChevronLeft,
  ChevronRight
} from 'lucide-react';
import { cn } from '../lib/utils';
import { motion, AnimatePresence } from 'motion/react';

interface ServerStatus {
  status: string;
  uptime_seconds: number;
}

export function Sidebar() {
  const [serverStatus, setServerStatus] = useState<'connected' | 'offline' | 'checking'>('checking');
  const [uptime, setUptime] = useState<number>(0);
  const [isCollapsed, setIsCollapsed] = useState(false);
  const navigate = useNavigate();

  useEffect(() => {
    const checkStatus = async () => {
      try {
        const res = await fetch('/api/v1/status');
        if (res.ok) {
          const data: ServerStatus = await res.json();
          setServerStatus('connected');
          setUptime(data.uptime_seconds);
        } else {
          setServerStatus('offline');
        }
      } catch (e) {
        setServerStatus('offline');
      }
    };

    checkStatus();
    const interval = setInterval(checkStatus, 10000);
    return () => clearInterval(interval);
  }, []);

  useEffect(() => {
    const handleResize = () => {
      if (window.innerWidth < 900) {
        setIsCollapsed(true);
      }
    };
    
    // Initial check
    handleResize();

    window.addEventListener('resize', handleResize);
    return () => window.removeEventListener('resize', handleResize);
  }, []);

  useEffect(() => {
    const handleKeyDown = (e: KeyboardEvent) => {
      if (e.metaKey || e.ctrlKey) {
        switch (e.key) {
          case '1': e.preventDefault(); navigate('/'); break;
          case '2': e.preventDefault(); navigate('/pipeline'); break;
          case '3': e.preventDefault(); navigate('/atoms'); break;
          case '4': e.preventDefault(); navigate('/quality'); break;
          case '5': e.preventDefault(); navigate('/settings'); break;
        }
      }
    };

    window.addEventListener('keydown', handleKeyDown);
    return () => window.removeEventListener('keydown', handleKeyDown);
  }, [navigate]);

  const navItems = [
    { name: 'Dashboard', icon: LayoutDashboard, path: '/' },
    { name: 'Pipeline', icon: GitBranch, path: '/pipeline' },
    { name: 'Atoms', icon: Atom, path: '/atoms' },
    { name: 'Quality Lab', icon: FlaskConical, path: '/quality' },
    { name: 'Settings', icon: Settings, path: '/settings' },
  ];

  const formatUptime = (seconds: number) => {
    const h = Math.floor(seconds / 3600);
    const m = Math.floor((seconds % 3600) / 60);
    return `${h}h ${m}m uptime`;
  };

  return (
    <motion.div 
      className="h-screen bg-gray-900 flex flex-col font-sans relative z-20"
      animate={{ width: isCollapsed ? 64 : 240 }}
      initial={false}
    >
      {/* Toggle Button */}
      <button 
        onClick={() => setIsCollapsed(!isCollapsed)}
        className="absolute -right-3 top-8 bg-gray-800 text-gray-400 hover:text-white rounded-full p-1 border border-gray-700 shadow-sm z-30 hidden md:block"
      >
        {isCollapsed ? <ChevronRight size={14} /> : <ChevronLeft size={14} />}
      </button>

      <div className={cn("p-6 flex items-center gap-3 overflow-hidden", isCollapsed && "px-4 justify-center")}>
        <div className="w-8 h-8 bg-gray-800 rounded-md flex-shrink-0 flex items-center justify-center text-white font-semibold">C</div>
        <AnimatePresence>
          {!isCollapsed && (
            <motion.span 
              initial={{ opacity: 0 }} 
              animate={{ opacity: 1 }} 
              exit={{ opacity: 0 }}
              className="font-semibold text-gray-100 text-lg whitespace-nowrap"
            >
              CSP
            </motion.span>
          )}
        </AnimatePresence>
      </div>

      <nav className="flex-1 px-3 space-y-1 mt-2">
        {navItems.map((item) => (
          <NavLink
            key={item.name}
            to={item.path}
            className={({ isActive }) =>
              cn(
                "flex items-center gap-3 px-3 py-2 text-sm font-medium rounded-md transition-colors relative group",
                isActive 
                  ? "bg-gray-800 text-white" 
                  : "text-gray-400 hover:text-gray-100 hover:bg-gray-800/50",
                isCollapsed && "justify-center px-2"
              )
            }
          >
            {({ isActive }) => (
              <>
                {isActive && (
                  <div className="absolute left-0 top-0 bottom-0 w-0.5 bg-blue-500 rounded-r-full" />
                )}
                <item.icon className={cn("w-5 h-5 flex-shrink-0", isActive ? "text-blue-400" : "text-gray-400")} />
                {!isCollapsed && (
                  <span className="whitespace-nowrap">{item.name}</span>
                )}
                {/* Tooltip for collapsed state */}
                {isCollapsed && (
                  <div className="absolute left-full ml-2 px-2 py-1 bg-gray-900 text-white text-xs rounded opacity-0 group-hover:opacity-100 transition-opacity whitespace-nowrap z-50 pointer-events-none border border-gray-700">
                    {item.name}
                  </div>
                )}
              </>
            )}
          </NavLink>
        ))}
      </nav>

      <div className="p-4 border-t border-gray-800">
        <div className={cn("flex items-center gap-3", isCollapsed && "justify-center")}>
          <div className={cn(
            "w-2.5 h-2.5 rounded-full flex-shrink-0 transition-colors duration-300",
            serverStatus === 'connected' ? "bg-emerald-500" : 
            serverStatus === 'offline' ? "bg-red-500" : "bg-gray-500"
          )} />
          
          {!isCollapsed && (
            <div className="flex flex-col overflow-hidden">
              <span className="text-xs font-medium text-gray-300 whitespace-nowrap">
                {serverStatus === 'connected' ? 'Server Online' : 
                 serverStatus === 'offline' ? 'Server Offline' : 'Checking...'}
              </span>
              {serverStatus === 'connected' && (
                <span className="text-[10px] text-gray-500 whitespace-nowrap">
                  {formatUptime(uptime)}
                </span>
              )}
            </div>
          )}
        </div>
      </div>
    </motion.div>
  );
}
