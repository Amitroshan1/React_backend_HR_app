import logo from "../assets/saffopeople-logo.png";

export const LandingFooter = () => (
  <footer className="lp-footer">
    <div className="lp-wrap">
      <div className="lp-foot">
        <div className="lp-foot-brand">
          <a href="/#home" className="lp-logo" aria-label="SaffoPeople home">
            <img src={logo} alt="SaffoPeople" className="lp-foot-logo" />
          </a>
          <p className="lp-foot-tag">A product of SaffoTech.</p>
        </div>
        <nav aria-label="Footer">
          <a href="/#home">Home</a>
        </nav>
      </div>
    </div>
    <div className="lp-copy-bar">
      <p className="lp-copy">© 2026 SaffoTech. All rights reserved.</p>
    </div>
  </footer>
);
