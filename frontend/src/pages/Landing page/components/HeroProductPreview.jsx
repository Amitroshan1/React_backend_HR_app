import { useEffect } from "react";
import { ClipboardCheck, ShieldCheck, UserRound } from "lucide-react";
import { useInView, useReducedMotion, useReveal } from "../hooks/useReveal";
import { HeroWorkflowRoutes } from "./HeroWorkflowRoutes";
import "../styles/HeroProductPreview.css";

const STORY_DURATION_MS = 3900;
const STORIES = [
  {
    id: "attendance",
    modules: ["Attendance", "Payroll"],
    title: "Attendance that reaches payroll",
    line: "Check-in → Manager reviews → Payable days ready",
    labels: ["Check-in", "Attendance review", "Payable days"],
  },
  {
    id: "leave",
    modules: ["Core HR", "Attendance"],
    title: "Leave, approved in minutes",
    line: "Employee applies → Manager approves → Balance updates",
    labels: ["Leave request", "Manager approval", "Leave balance"],
  },
  {
    id: "claim",
    modules: ["Payroll"],
    title: "Claims without chasing",
    line: "Upload bill → Accounts verifies → Finance pays",
    labels: ["Bill upload", "Accounts review", "Finance payout"],
  },
  {
    id: "hire",
    modules: ["Recruitment", "Core HR", "IT Assets"],
    title: "Hire to first day, ready",
    line: "Offer sent → HR onboards → IT assigns laptop",
    labels: ["Offer sent", "HR onboarding", "Laptop assignment"],
  },
];

const ORBITS = [
  {
    id: "self-service",
    className: "lp-orbit-1",
    icon: <UserRound aria-hidden="true" />,
  },
  {
    id: "approvals",
    className: "lp-orbit-2",
    icon: <ClipboardCheck aria-hidden="true" />,
  },
  {
    id: "access-controls",
    className: "lp-orbit-3",
    icon: <ShieldCheck aria-hidden="true" />,
  },
];

const STATIC = [
  {
    title: "Core HR",
    text: "People & records",
    tone: "violet",
    icon: (
      <svg viewBox="0 0 24 24" fill="none" aria-hidden="true">
        <circle cx="9" cy="8" r="3" stroke="currentColor" strokeWidth="1.8" />
        <path
          d="M3.5 19c.6-3.2 2.8-5 5.5-5s4.9 1.8 5.5 5"
          stroke="currentColor"
          strokeWidth="1.8"
          strokeLinecap="round"
        />
        <circle cx="17" cy="9" r="2.4" stroke="currentColor" strokeWidth="1.8" />
        <path
          d="M15.2 19c.4-2.2 1.8-3.5 3.8-3.5.7 0 1.3.1 1.9.4"
          stroke="currentColor"
          strokeWidth="1.8"
          strokeLinecap="round"
        />
      </svg>
    ),
  },
  {
    title: "Recruitment",
    text: "Hiring & onboarding",
    tone: "blue",
    icon: (
      <svg viewBox="0 0 24 24" fill="none" stroke="currentColor" strokeWidth="1.8" aria-hidden="true">
        <rect x="3" y="7" width="18" height="14" rx="2" />
        <path d="M8 7V5a2 2 0 0 1 2-2h4a2 2 0 0 1 2 2v2M3 13h18M10 13v2h4v-2" />
      </svg>
    ),
  },
  {
    title: "Performance",
    text: "Reviews & confirmation",
    tone: "rose",
    icon: (
      <svg viewBox="0 0 24 24" fill="none" aria-hidden="true">
        <path
          d="M4 16a8 8 0 0 1 14.5-4.5"
          stroke="currentColor"
          strokeWidth="1.8"
          strokeLinecap="round"
        />
        <path d="M12 12l5-2" stroke="currentColor" strokeWidth="1.8" strokeLinecap="round" />
        <circle cx="12" cy="12" r="1.6" fill="currentColor" />
        <path d="M5 19h14" stroke="currentColor" strokeWidth="1.8" strokeLinecap="round" />
      </svg>
    ),
  },
  {
    title: "Attendance",
    text: "Time & leave",
    tone: "blue",
    icon: (
      <svg viewBox="0 0 24 24" fill="none" aria-hidden="true">
        <rect x="3" y="5" width="18" height="16" rx="3" stroke="currentColor" strokeWidth="1.8" />
        <path d="M3 10h18" stroke="currentColor" strokeWidth="1.8" />
        <path d="M8 3v4M16 3v4" stroke="currentColor" strokeWidth="1.8" strokeLinecap="round" />
      </svg>
    ),
  },
  {
    title: "Payroll",
    text: "Salary & claims",
    tone: "amber",
    icon: (
      <svg viewBox="0 0 24 24" fill="none" aria-hidden="true">
        <ellipse cx="12" cy="6" rx="7" ry="3" stroke="currentColor" strokeWidth="1.8" />
        <path
          d="M5 6v4c0 1.7 3.1 3 7 3s7-1.3 7-3V6"
          stroke="currentColor"
          strokeWidth="1.8"
        />
        <path
          d="M5 10v4c0 1.7 3.1 3 7 3s7-1.3 7-3v-4"
          stroke="currentColor"
          strokeWidth="1.8"
        />
      </svg>
    ),
  },
  {
    title: "IT Assets",
    text: "Devices & returns",
    tone: "indigo",
    icon: (
      <svg viewBox="0 0 24 24" fill="none" aria-hidden="true">
        <rect x="3" y="5" width="18" height="12" rx="2" stroke="currentColor" strokeWidth="1.8" />
        <path d="M8 21h8M12 17v4" stroke="currentColor" strokeWidth="1.8" strokeLinecap="round" />
      </svg>
    ),
  },
  {
    title: "Inventory",
    text: "Stock & items",
    tone: "green",
    icon: (
      <svg viewBox="0 0 24 24" fill="none" aria-hidden="true">
        <path
          d="M12 3 20 7.5v9L12 21 4 16.5v-9L12 3Z"
          stroke="currentColor"
          strokeWidth="1.8"
          strokeLinejoin="round"
        />
        <path d="M12 12 20 7.5M12 12v9M12 12 4 7.5" stroke="currentColor" strokeWidth="1.8" />
      </svg>
    ),
  },
];

export const HeroProductPreview = ({ index, onAdvance }) => {
  const story = STORIES[index];
  const [previewRef, inView] = useInView({ threshold: 0.15, rootMargin: "0px" });

  const reduce = useReducedMotion();

  useEffect(() => {
    if (reduce || !inView) return undefined;

    let timer;
    const schedule = () => {
      window.clearTimeout(timer);
      if (!document.hidden) timer = window.setTimeout(() => onAdvance((index + 1) % STORIES.length), STORY_DURATION_MS);
    };
    schedule();
    document.addEventListener("visibilitychange", schedule);
    return () => {
      window.clearTimeout(timer);
      document.removeEventListener("visibilitychange", schedule);
    };
  }, [inView, index, onAdvance, reduce]);

  return (
    <div ref={previewRef} className="lp-preview" data-play={inView && !reduce}>
      <div className="lp-preview-stage">
        <HeroWorkflowRoutes storyId={story.id} running={inView && !reduce} />
        {ORBITS.map((orbit, slot) => (
          <div
            key={orbit.id}
            className={`lp-preview-orbit ${orbit.className} lp-orbit-${orbit.id}`}
            aria-hidden="true"
            data-pointer-motion
          >
            <span className="lp-orbit-activation" aria-hidden="true" />
            <span className="lp-orbit-icon" key={story.id}>{orbit.icon}</span>
            <span className="lp-orbit-labels">
              {STORIES.map((item) => (
                <span key={item.id} className="lp-orbit-label" data-current={item.id === story.id}>
                  {item.labels[slot]}
                </span>
              ))}
            </span>
          </div>
        ))}

        <div className="lp-preview-center">
          <p className="lp-preview-kicker">SaffoPeople in action</p>
          <div className="lp-preview-stories">
            {STORIES.map((item) => (
              <div key={item.id} className="lp-preview-story" data-current={item.id === story.id}
                aria-hidden={item.id !== story.id}>
                <h3>{item.title}</h3>
                <p className="lp-preview-line">{item.line}</p>
              </div>
            ))}
          </div>
          <div className="lp-preview-path" aria-hidden="true" key={story.id}>
            <span className="lp-path-dot" />
            <span className="lp-path-line" />
            <span className="lp-path-dot" />
            <span className="lp-path-line" />
            <span className="lp-path-dot" />
          </div>
        </div>
      </div>
      <div className="lp-preview-progress" aria-hidden="true">
        {STORIES.map((item, chapter) => (
          <span
            key={item.id}
            data-chapter={chapter < index ? "complete" : chapter === index ? "current" : "upcoming"}
            data-playing={inView && !reduce}
            style={{ "--story-duration": `${STORY_DURATION_MS}ms` }}
          />
        ))}
      </div>
    </div>
  );
};

export const HeroModuleStrip = ({ entranceReady, storyIndex }) => {
  const [stripRef, stripVisible] = useReveal({ threshold: 0.25, rootMargin: "0px" });
  const activeStory = STORIES[storyIndex];
  const cardsIn = entranceReady ? "lp-hero-in" : "";
  return (
    <div className="lp-preview-static" ref={stripRef} data-strip-visible={stripVisible}>
      <p className={`lp-preview-static-label lp-hero-enter lp-preview-card-d0 ${cardsIn}`}>
        Built for your whole workplace
      </p>
      <ul tabIndex={0} aria-label="SaffoPeople modules">
        {STATIC.map((item, i) => {
          const moduleStep = activeStory.modules.indexOf(item.title);
          return (
            <li
              key={item.title}
              className={`lp-module-card lp-tone-${item.tone} lp-hero-in`}
              style={{ "--module-order": i, "--module-story-step": Math.max(0, moduleStep) }}
              data-pointer-motion
              data-module={item.title}
              data-story-active={moduleStep >= 0}
            >
              <span className="lp-module-icon" aria-hidden="true">
                {item.icon}
              </span>
              <b>{item.title}</b>
              <span>{item.text}</span>
            </li>
          );
        })}
      </ul>
    </div>
  );
};
