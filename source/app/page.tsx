import {Footer, Header, LINKS, USEFUL_CALCULATORS} from "./site";

const jobs = [
  ["Service call", "A customer calls about a leak. Check past visits at that address, dispatch a technician and turn the recorded work into an invoice.", "See the service workflow", "/contractor-connection/#service"],
  ["Quick Quote", "Price a small job while you’re on site. List the work and materials, share a quote and carry the details into a project when the customer agrees.", "See how pricing works", "/price/"],
  ["Construction project", "Start with drawings and quantities. Check expected profit, approve the estimate and send a proposal for signature with CaliSIGN.", "Follow a project", "/plan/"],
] as const;

export default function Home(){
  return <><Header/><main>
    <section className="hero">
      <div className="hero-art"/>
      <a className="hero-tool-link hero-calc-icon" href={USEFUL_CALCULATORS.href} aria-label="Open Useful Calculators"><img src={USEFUL_CALCULATORS.icon} alt={USEFUL_CALCULATORS.alt} width={600} height={600}/></a>
      <div className="hero-copy"><div className="hero-copy-inner">
        <p className="kicker">CALIBRAYTAI V2</p>
        <h1>From the first call<br/><span>to the final invoice.</span></h1>
        <p>Quote a repair, schedule a crew or manage a full build. See what each job costs and what you expect to earn.</p>
        <div className="actions"><a className="btn primary" href="/contractor-connection/">For contractors</a><a className="btn ghost" href="/supplier-integration/">For suppliers</a></div>
      </div></div>
    </section>
    <section className="section mist today-band" id="today"><div className="wrap">
      <p className="eyebrow">START A JOB</p><h2>What’s on your schedule today?</h2>
      <div className="cards today-cards">{jobs.map(([name,text,action,url])=>
        <a className="card today-card" key={name} href={url}><h3>{name}</h3><p>{text}</p><span className="today-more">{action} →</span></a>)}</div>
      <div className="signin-band" aria-label="Sign in"><span>Already using CalibraytAI?</span><a className="btn primary" href={LINKS.contractor}>Contractor sign-in</a><a className="btn outline" href={LINKS.supplier}>Supplier Hub sign-in</a><a className="btn outline" href={LINKS.training}>Training Centre</a></div>
    </div></section>
    <section className="contrast-grid"><div className="contrast-copy dark">
      <p className="eyebrow">TIME &amp; MONEY</p><h2>What will this job earn?</h2>
      <p>Review time, receipts and invoices. Compare actual costs with the estimate, then enter the work left to do for a preview of your profit at completion.</p>
      <a className="btn primary" href="/monitor/">Explore the forecast</a>
    </div><div className="contrast-visual"><img src="/03-monitor-estimate-actual-icf-approved.png" alt="Estimated and actual costs on a foundation project"/></div></section>
    <section className="section light" id="lifecycle"><div className="wrap center">
      <p className="eyebrow">FOLLOW A BUILD</p><h2>From drawings to the final walkthrough</h2>
      <p className="lede">Choose a stage to see how decisions in the office carry through to the crew on site.</p>
      <div className="home-tiles">{["plan","price","contract","build","monitor","learn"].map(phase=><a key={phase} href={"/"+phase+"/"}>{phase.toUpperCase()}</a>)}</div>
      <div className="visual"><img src="/02-project-lifecycle-house-approved.png" alt="A house project from planning through construction and review"/></div>
    </div></section>
    <section className="contrast-grid"><div className="contrast-visual"><img src="/calibraytai-supplier-connection-hero-v1.png" alt="Material supply for a construction job"/></div>
      <div className="contrast-copy dark"><p className="eyebrow">SUPPLIER HUB</p><h2>Keep deliveries on track.</h2><p>Suppliers can quote a material request, confirm a purchase order or flag a problem. The office can follow the order through delivery.</p><a className="btn primary" href="/supplier-integration/">Explore Supplier Hub</a></div>
    </section>
    <section className="section mist"><div className="wrap center"><p className="eyebrow">GETTING STARTED</p><h2>Practise a job with your team.</h2>
      <p className="lede">Choose your primary trade and add others if needed. In the Training Centre, office staff, crews and suppliers can practise with fictional jobs and return to their saved lesson.</p>
      <a className="btn primary" href={LINKS.training}>Open the Training Centre</a>
    </div></section>
  </main><Footer/></>
}
