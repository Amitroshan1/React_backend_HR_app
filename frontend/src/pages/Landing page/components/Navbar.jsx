import { useEffect, useLayoutEffect, useRef, useState } from "react";
import { useLocation, useNavigate } from "react-router-dom";
import logo from "../assets/saffopeople-logo.png";
import { usePointerMotion } from "../hooks/useReveal";
import "../styles/Navbar.css";

const NAV_LINKS = [
  { id: "home", name: "Home", href: "#home" },
  { id: "capabilities", name: "Features", href: "#platform" },
  { id: "how", name: "How it works", href: "#roles" },
  { id: "plans", name: "Plans", href: "#plans" },
  { id: "about", name: "About us", href: "/about", route: true },
  { id: "contact", name: "Contact", href: "#contact" },
];

/** Section → active navigation item and header palette on the home page. */
const SECTION_NAV = [
  { selector: "#home", nav: "home", theme: "plum" },
  { selector: "#platform", nav: "capabilities", theme: "paper" },
  { selector: "#capabilities", nav: "capabilities", theme: "blue" },
  { selector: ".ps-convergence", nav: "capabilities", theme: "indigo" },
  { selector: "#security", nav: "capabilities", theme: "navy" },
  { selector: "#roles", nav: "how", theme: "blue" },
  { selector: ".ps-journey", nav: "how", theme: "paper" },
  { selector: "#workflows", nav: "how", theme: "blue" },
  { selector: "#plans", nav: "plans", theme: "blue" },
  { selector: "#faq", nav: "contact", theme: "paper" },
  { selector: "#contact", nav: "contact", theme: "navy" },
  { selector: ".lp-footer", nav: "contact", theme: "paper" },
];

const Chevron = () => (
  <svg width="12" height="12" viewBox="0 0 12 12" fill="none" aria-hidden="true">
    <path d="M3 4.5L6 7.5L9 4.5" stroke="currentColor" strokeWidth="1.6" strokeLinecap="round" strokeLinejoin="round" />
  </svg>
);

export const Navbar = ({ onSignIn }) => {
  const navigate = useNavigate();
  const location = useLocation();
  const onAbout = location.pathname === "/about";
  const onHome = location.pathname === "/";

  const [menuOpen, setMenuOpen] = useState(false);
  const [openDropdown, setOpenDropdown] = useState(null);
  const [activeId, setActiveId] = useState(onAbout ? "about" : "home");
  const [navTheme, setNavTheme] = useState("plum");
  const [scrolled, setScrolled] = useState(false);
  const navRef = useRef(null);
  const linksRef = useRef(null);
  usePointerMotion(navRef, onHome);
  useLayoutEffect(() => {
    if (!onHome) return undefined;
    const list = linksRef.current;
    const activeLink = list.querySelector('[aria-current="page"]');
    if (!activeLink) return undefined;
    const positionIndicator = () => {
      const { offsetLeft, offsetTop, offsetWidth, offsetHeight } = activeLink;
      if (!offsetWidth) return;
      list.style.setProperty("--lp-nav-x", `${activeLink.parentElement.offsetLeft + offsetLeft}px`);
      list.style.setProperty("--lp-nav-y", `${activeLink.parentElement.offsetTop + offsetTop}px`);
      list.style.setProperty("--lp-nav-width", `${offsetWidth}px`);
      list.style.setProperty("--lp-nav-height", `${offsetHeight}px`);
      list.dataset.indicator = "true";
    };
    positionIndicator();
    const observer = new ResizeObserver(positionIndicator);
    observer.observe(list);
    observer.observe(activeLink);
    return () => observer.disconnect();
  }, [activeId, onHome]);
  useEffect(() => {
    const onDocClick = (e) => {
      if (!navRef.current?.contains(e.target)) setOpenDropdown(null);
    };
    document.addEventListener("click", onDocClick);
    return () => document.removeEventListener("click", onDocClick);
  }, []);

  useLayoutEffect(() => {
    let frame = null;
    const header = navRef.current.closest(".lp-header");
    const page = header.closest(".landing-page");
    const sections = onHome
      ? SECTION_NAV.map((section) => ({ ...section, element: page.querySelector(section.selector) }))
        .filter(({ element }) => element)
      : [];
    let marker = 0;

    const update = () => {
      frame = null;
      setScrolled(window.scrollY > 8);
      if (sections.length) {
        const section = sections.findLast(({ element }) => element.getBoundingClientRect().top <= marker + .5)
          ?? sections[0];
        setActiveId(section.nav);
        setNavTheme(section.theme);
      } else if (onAbout) {
        setActiveId("about");
      }
    };

    const onScroll = () => {
      if (frame === null) frame = window.requestAnimationFrame(update);
    };

    const updateMarker = () => {
      // Use the closed header height. Opening the mobile menu must not move the section boundary.
      marker = parseFloat(getComputedStyle(header).getPropertyValue("--lp-home-header-height")) || 0;
      onScroll();
    };
    const observer = new ResizeObserver(onScroll);
    for (const { element } of sections) observer.observe(element);
    updateMarker();
    window.addEventListener("scroll", onScroll, { passive: true });
    window.addEventListener("resize", updateMarker);
    return () => {
      observer.disconnect();
      if (frame !== null) window.cancelAnimationFrame(frame);
      window.removeEventListener("scroll", onScroll);
      window.removeEventListener("resize", updateMarker);
    };
  }, [onHome, onAbout]);

  const closeMenu = () => {
    setMenuOpen(false);
    setOpenDropdown(null);
  };

  const goHomeHash = (hash) => {
    const id = hash.replace(/^#/, "") || "home";
    if (onHome) {
      const behavior = window.matchMedia("(prefers-reduced-motion: reduce)").matches ? "instant" : "smooth";
      if (!id || id === "home") {
        window.scrollTo({ top: 0, behavior });
        window.history.replaceState(null, "", "#home");
        return;
      }
      const el = document.getElementById(id);
      if (el) {
        el.scrollIntoView({ behavior, block: "start" });
        window.history.replaceState(null, "", `#${id}`);
      }
      return;
    }
    navigate(id === "home" ? "/#home" : `/#${id}`);
  };

  const activateAndScroll = (navId, href, { keepDropdown = false, keepMobile = false } = {}) => {
    if (!onHome) setActiveId(navId);
    if (!keepDropdown) setOpenDropdown(null);
    if (!keepMobile) setMenuOpen(false);
    goHomeHash(href);
  };

  const handleNavClick = (link, e) => {
    e.preventDefault();

    if (link.route) {
      setActiveId(link.id);
      setOpenDropdown(null);
      setMenuOpen(false);
      navigate(link.href);
      return;
    }

    if (link.menu) {
      const opening = openDropdown !== link.id;
      setOpenDropdown(opening ? link.id : null);
      activateAndScroll(link.id, link.href, { keepDropdown: opening });
      return;
    }

    activateAndScroll(link.id, link.href);
  };

  const handleSubClick = (parentId, href, e) => {
    e.preventDefault();
    activateAndScroll(parentId, href);
  };

  return (
    <header className={`lp-header ${scrolled ? "lp-header-scrolled" : ""}`} data-hero-navbar={onHome || undefined}
      data-nav-theme={onHome ? navTheme : undefined}>
      <div className="lp-wrap" ref={navRef}>
        <div className="lp-nav-glass">
          <a
            href="/#home"
            className="lp-nav-brand"
            aria-label="SaffoPeople home"
            data-pointer-motion
            onClick={(e) => {
              e.preventDefault();
              activateAndScroll("home", "#home");
            }}
          >
            <img src={logo} alt="SaffoPeople" className="lp-nav-logo" />
          </a>

          <span className="lp-nav-divider" aria-hidden="true" />

          <nav className="lp-nav-center" aria-label="Primary">
            <ul className="lp-nav-links" ref={linksRef}>
              {NAV_LINKS.map((link) => (
                <li key={link.id} className={link.menu ? "lp-has-menu" : undefined}>
                  <a
                    href={link.route ? link.href : link.href}
                    className={`lp-nav-link ${activeId === link.id ? "lp-active" : ""}`}
                    onClick={(e) => handleNavClick(link, e)}
                    aria-current={activeId === link.id ? "page" : undefined}
                    aria-expanded={link.menu ? openDropdown === link.id : undefined}
                  >
                    {link.name}
                    {link.menu ? <Chevron /> : null}
                    {activeId === link.id ? <span className="lp-nav-dot" aria-hidden="true" /> : null}
                  </a>
                  {link.menu && openDropdown === link.id ? (
                    <div className="lp-nav-dropdown" role="menu">
                      {link.menu.map((item) => (
                        <a
                          key={item.href + item.name}
                          href={item.href}
                          role="menuitem"
                          onClick={(e) => handleSubClick(link.id, item.href, e)}
                        >
                          {item.name}
                        </a>
                      ))}
                    </div>
                  ) : null}
                </li>
              ))}
            </ul>
          </nav>

          <div className="lp-nav-actions">
            <button type="button" className="lp-signin lp-signin-btn" onClick={onSignIn} data-pointer-motion>
              Sign in
            </button>
          </div>

          <button
            type="button"
            className="lp-hamburger"
            aria-label="Toggle menu"
            aria-expanded={menuOpen}
            onClick={() => setMenuOpen((v) => !v)}
          >
            <span style={{ transform: menuOpen ? "rotate(45deg) translate(5px, 5px)" : undefined }} />
            <span style={{ opacity: menuOpen ? 0 : 1 }} />
            <span style={{ transform: menuOpen ? "rotate(-45deg) translate(5px, -5px)" : undefined }} />
          </button>
        </div>

        <div className={`lp-mobile-menu ${menuOpen ? "lp-open" : ""}`}>
          {NAV_LINKS.map((link) => (
            <div key={link.id} className="lp-mobile-group">
              <a
                href={link.href}
                className={activeId === link.id ? "lp-active" : undefined}
                aria-current={activeId === link.id ? "page" : undefined}
                onClick={(e) => {
                  e.preventDefault();
                  if (link.route) {
                    setActiveId(link.id);
                    closeMenu();
                    navigate(link.href);
                    return;
                  }
                  if (link.menu) {
                    setOpenDropdown((prev) => (prev === link.id ? null : link.id));
                    activateAndScroll(link.id, link.href, { keepMobile: true, keepDropdown: true });
                    return;
                  }
                  activateAndScroll(link.id, link.href);
                }}
              >
                {link.name}
                {link.menu ? <Chevron /> : null}
              </a>
              {link.menu && openDropdown === link.id
                ? link.menu.map((item) => (
                    <a
                      key={item.name}
                      href={item.href}
                      className="lp-mobile-sub"
                      onClick={(e) => handleSubClick(link.id, item.href, e)}
                    >
                      {item.name}
                    </a>
                  ))
                : null}
            </div>
          ))}
          <button
            type="button"
            className="lp-mobile-signin"
            onClick={() => {
              closeMenu();
              onSignIn?.();
            }}
          >
            Sign in
          </button>
        </div>
      </div>
    </header>
  );
};
