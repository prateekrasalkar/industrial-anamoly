import './homepage.css';
import Header from './Header';
import HeroSection from './HeroSection';
import FeatureGrid from './FeatureGrid';
import WorkflowSection from './WorkflowSection';

const Homepage = () => {
    return (
        <div className="homepage-shell" id="home">
            <Header />
            <main className="page-main">
                <HeroSection />
                <FeatureGrid />
                <WorkflowSection />
                <section className="dataset-rules" aria-labelledby="dataset-rules-title">
                    <div>
                        <p className="eyebrow">Before you upload</p>
                        <h2 id="dataset-rules-title">Dataset format rules</h2>
                        <p className="dataset-rules-intro">Use a clean tabular sensor file so the platform can preprocess it and run reliable anomaly detection.</p>
                    </div>
                    <div className="dataset-rules-grid">
                        <div><strong>Accepted files</strong><span>CSV, XLSX, XLS, MAT, Parquet, or ZIP containing a table</span></div>
                        <div><strong>Required structure</strong><span>One header row and one observation per row</span></div>
                        <div><strong>Sensor inputs</strong><span>Numeric measurement columns such as temperature, pressure, vibration, or current</span></div>
                        <div><strong>Labelled data</strong><span>Include a target column such as Failure or Anomaly with at least two classes</span></div>
                        <div><strong>Unlabelled data</strong><span>Use sensor columns only and choose Isolation Forest or another unsupervised model</span></div>
                        <div><strong>Important</strong><span>Do not select IDs, timestamps, benchmark metrics, or the target column as sensors</span></div>
                    </div>
                    <pre className="dataset-example">{`Timestamp,Temperature_C,Vibration_mm_s,Pressure_bar,Failure\n2026-01-01T00:00:00,54.1,1.2,5.02,0\n2026-01-01T00:01:00,91.4,7.8,6.70,1`}</pre>
                </section>
            </main>
        </div>
    );
};

export default Homepage;
