import Link from 'next/link';
import './Footer.css';

export default function Footer() {
    return (
        <footer className="site-footer">
            <Link href="/" className="footer-brand">
                <span className="brand-mark" aria-hidden="true"><span className="brand-mark-inner" /></span>
                <span><strong>Industrial Machine Anomaly Detection</strong><small>Towards safer, smarter and more reliable industrial operations.</small></span>
            </Link>
            <span className="footer-copyright">Copyright © Made by Dhanashri Pawar. Deployed on 2026.</span>
        </footer>
    );
}
