import HrModuleHeader from './HrModuleHeader';
import { useEffect } from 'react';
import EmployeeChangeRequests from '../Admin/EmployeeChangeRequests';
import { markRequestHistorySeen } from './hrRequestHistorySeen';

/**
 * Standalone Request History for HR (Admin approve/reject outcomes).
 */
export default function HrRequestHistory({ onBack }) {
  useEffect(() => {
    markRequestHistorySeen();
  }, []);

  return (
    <EmployeeChangeRequests
      mode="hr"
      onBack={onBack}
      header={<HrModuleHeader group="people" title="Request history" onBack={onBack}
        description="Track requests sent to Admin, review decisions and inspect each change." />}
    />
  );
}
