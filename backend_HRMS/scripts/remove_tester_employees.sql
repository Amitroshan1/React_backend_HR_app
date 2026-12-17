-- MySQL 8 / HRMS. Use a fresh connection in the intended database.
-- 1. Run only this SELECT first. Review the names, company IDs and account IDs.
SELECT tenant_id, id, emp_id, first_name, email, emp_type
FROM admins
WHERE LOWER(TRIM(first_name)) LIKE 'tester%'
ORDER BY tenant_id, id;

-- 2. Back up the database. Run the rest in a dedicated session during a quiet window.
-- Set ONE tenant ID and the exact numeric admins.id values from the preview.
-- Example: SET @company = 7, @reviewed = JSON_ARRAY(42, 68), @apply = 0;
-- 0 performs the deletes and rolls back. Only 1 commits. Re-run with 1 after checking.
-- CREATE/DROP PROCEDURE commit any prior transaction on this connection.
SET @company = NULL, @reviewed = JSON_ARRAY(), @apply = 0;

DELIMITER $$
CREATE PROCEDURE hrms_remove_reviewed_testers_v1(IN company_id INT, IN reviewed JSON, IN do_commit INT)
SQL SECURITY INVOKER
cleanup: BEGIN
    DECLARE matched INT DEFAULT 0;
    DECLARE EXIT HANDLER FOR SQLEXCEPTION
    BEGIN
        ROLLBACK;
        DROP TEMPORARY TABLE IF EXISTS hrms_tester_targets;
        RESIGNAL;
    END;

    IF company_id IS NULL OR company_id <= 0 OR reviewed IS NULL
       OR JSON_TYPE(reviewed) <> 'ARRAY' OR JSON_LENGTH(reviewed) = 0 THEN
        SELECT 'No changes. Supply a company ID and reviewed account IDs.' AS result;
        LEAVE cleanup;
    END IF;
    IF @@SESSION.foreign_key_checks <> 1 OR EXISTS (
        SELECT 1 FROM information_schema.tables
        WHERE table_schema = DATABASE() AND table_type = 'BASE TABLE' AND engine <> 'InnoDB'
    ) THEN
        SIGNAL SQLSTATE '45000' SET MESSAGE_TEXT = 'Requires InnoDB tables and enabled foreign key checks.';
    END IF;

    CREATE TEMPORARY TABLE hrms_tester_targets (id INT PRIMARY KEY) ENGINE=InnoDB;
    START TRANSACTION;
    INSERT INTO hrms_tester_targets (id)
    SELECT a.id FROM admins AS a
    WHERE a.tenant_id = company_id
      AND LOWER(TRIM(a.first_name)) LIKE 'tester%'
      AND JSON_CONTAINS(reviewed, CAST(a.id AS JSON))
    FOR UPDATE;
    SET matched = ROW_COUNT();
    IF matched <> JSON_LENGTH(reviewed) THEN
        SIGNAL SQLSTATE '45000' SET MESSAGE_TEXT = 'IDs missing, duplicated, outside the company, or no longer named Tester. Review again.';
    END IF;
    SELECT a.tenant_id, a.id, a.emp_id, a.first_name, a.email
    FROM admins a JOIN hrms_tester_targets t ON t.id = a.id ORDER BY a.id;

    -- Children of employee-owned records, including replies and reviews by others.
    DELETE c FROM `punch_sessions` c JOIN `punch` p ON p.id = c.punch_id
        JOIN hrms_tester_targets t ON t.id = p.admin_id;
    DELETE c FROM `expense_line_item` c JOIN `expense_claim_header` p ON p.id = c.claim_id
        JOIN hrms_tester_targets t ON t.id = p.admin_id;
    DELETE c FROM `manager_reviews` c JOIN `employee_performance` p ON p.id = c.performance_id
        JOIN hrms_tester_targets t ON t.id = p.admin_id;
    DELETE c FROM `query_replies` c JOIN `queries` p ON p.id = c.query_id
        JOIN hrms_tester_targets t ON t.id = p.admin_id;
    DELETE c FROM `tax_approval_history` c JOIN `employee_tax_declarations` p ON p.id = c.declaration_id
        JOIN hrms_tester_targets t ON t.id = p.admin_id;
    DELETE c FROM `tax_declaration_documents` c JOIN `employee_tax_declarations` p ON p.id = c.declaration_id
        JOIN hrms_tester_targets t ON t.id = p.admin_id;
    DELETE c FROM `tax_declaration_items` c JOIN `employee_tax_declarations` p ON p.id = c.declaration_id
        JOIN hrms_tester_targets t ON t.id = p.admin_id;
    DELETE c FROM `payroll_audit_logs` c JOIN `monthly_payrolls` p ON p.id = c.payroll_id
        JOIN hrms_tester_targets t ON t.id = p.admin_id;

    -- Only employee/recipient links. Never follow a reviewer, creator or manager
    -- reference to delete another person's record or a shared inventory item.
    DELETE r FROM `geo_punch_attempts` r JOIN hrms_tester_targets t ON t.id = r.admin_id;
    DELETE r FROM `geo_engine_comparisons` r JOIN hrms_tester_targets t ON t.id = r.admin_id;
    DELETE r FROM `attendance_change_requests` r JOIN hrms_tester_targets t ON t.id = r.admin_id;
    DELETE r FROM `attendance_regularizations` r JOIN hrms_tester_targets t ON t.id = r.admin_id;
    DELETE r FROM `punch` r JOIN hrms_tester_targets t ON t.id = r.admin_id;
    DELETE r FROM `comp_off_gains` r JOIN hrms_tester_targets t ON t.id = r.admin_id;
    DELETE r FROM `leave_balances` r JOIN hrms_tester_targets t ON t.id = r.admin_id;
    DELETE r FROM `leave_accrual_log` r JOIN hrms_tester_targets t ON t.id = r.admin_id;
    DELETE r FROM `leave_applications` r JOIN hrms_tester_targets t ON t.id = r.admin_id;
    DELETE r FROM `work_from_home_applications` r JOIN hrms_tester_targets t ON t.id = r.admin_id;
    DELETE r FROM `expense_claim_header` r JOIN hrms_tester_targets t ON t.id = r.admin_id;
    DELETE r FROM `employee_performance` r JOIN hrms_tester_targets t ON t.id = r.admin_id;
    DELETE r FROM `query_replies` r JOIN hrms_tester_targets t ON t.id = r.admin_id;
    DELETE r FROM `queries` r JOIN hrms_tester_targets t ON t.id = r.admin_id;
    DELETE r FROM `noc_department_requests` r JOIN hrms_tester_targets t ON t.id = r.admin_id;
    DELETE r FROM `noc_application_requests` r JOIN hrms_tester_targets t ON t.id = r.admin_id;
    DELETE r FROM `noc_upload` r JOIN hrms_tester_targets t ON t.id = r.admin_id;
    DELETE r FROM `noc` r JOIN hrms_tester_targets t ON t.id = r.admin_id;
    DELETE r FROM `exit_interviews` r JOIN hrms_tester_targets t ON t.id = r.admin_id;
    DELETE r FROM `fnf_settlements` r JOIN hrms_tester_targets t ON t.id = r.admin_id;
    DELETE r FROM `resignations` r JOIN hrms_tester_targets t ON t.id = r.admin_id;
    DELETE r FROM `employee_exit_history` r JOIN hrms_tester_targets t ON t.id = r.admin_id;
    DELETE r FROM `employee_archive` r JOIN hrms_tester_targets t ON t.id = r.admin_id;
    DELETE r FROM `employee_tax_declarations` r JOIN hrms_tester_targets t ON t.id = r.admin_id;
    DELETE r FROM `salary_revision_requests` r JOIN hrms_tester_targets t ON t.id = r.admin_id;
    DELETE r FROM `probation_reviews` r JOIN hrms_tester_targets t ON t.id = r.admin_id;
    DELETE r FROM `ctc_change_requests` r JOIN hrms_tester_targets t ON t.id = r.admin_id;
    DELETE r FROM `ctc_breakup_revisions` r JOIN hrms_tester_targets t ON t.id = r.admin_id;
    DELETE r FROM `ctc_breakups` r JOIN hrms_tester_targets t ON t.id = r.admin_id;
    DELETE r FROM `employee_salary_loans` r JOIN hrms_tester_targets t ON t.id = r.admin_id;
    DELETE r FROM `payroll_batch_members` r JOIN hrms_tester_targets t ON t.id = r.admin_id;
    DELETE r FROM `monthly_payrolls` r JOIN hrms_tester_targets t ON t.id = r.admin_id;
    DELETE r FROM `payroll_openings` r JOIN hrms_tester_targets t ON t.id = r.admin_id;
    DELETE r FROM `payslips` r JOIN hrms_tester_targets t ON t.id = r.admin_id;
    DELETE r FROM `form16` r JOIN hrms_tester_targets t ON t.id = r.admin_id;
    DELETE r FROM `employee_accounts` r JOIN hrms_tester_targets t ON t.id = r.admin_id;
    DELETE r FROM `notification_states` r JOIN hrms_tester_targets t ON t.id = r.recipient_admin_id;
    DELETE r FROM `notifications` r JOIN hrms_tester_targets t ON t.id = r.recipient_admin_id;
    DELETE r FROM `asset_assignment_requests` r JOIN hrms_tester_targets t ON t.id = r.employee_admin_id WHERE r.tenant_id = company_id;
    DELETE r FROM `employee_profile_change_requests` r JOIN hrms_tester_targets t ON t.id = r.employee_admin_id WHERE r.tenant_id = company_id;
    DELETE r FROM `employee_signatures` r JOIN hrms_tester_targets t ON t.id = r.admin_id;
    DELETE r FROM `employee_circle_history` r JOIN hrms_tester_targets t ON t.id = r.admin_id;
    DELETE r FROM `employee_employment_status_history` r JOIN hrms_tester_targets t ON t.id = r.admin_id;
    DELETE r FROM `policy_acknowledgments` r JOIN hrms_tester_targets t ON t.id = r.admin_id;
    DELETE r FROM `employee_module_access_audit` r JOIN hrms_tester_targets t ON t.id = r.admin_id WHERE r.tenant_id = company_id;
    DELETE r FROM `employee_module_access` r JOIN hrms_tester_targets t ON t.id = r.admin_id;
    DELETE r FROM `compensation_view_logs` r JOIN hrms_tester_targets t ON t.id = r.target_admin_id;
    DELETE r FROM `otps` r JOIN hrms_tester_targets t ON t.id = r.admin_id;
    DELETE r FROM `upload_docs` r JOIN hrms_tester_targets t ON t.id = r.admin_id;
    DELETE r FROM `previous_companies` r JOIN hrms_tester_targets t ON t.id = r.admin_id;
    DELETE r FROM `education` r JOIN hrms_tester_targets t ON t.id = r.admin_id;
    DELETE r FROM `family_details` r JOIN hrms_tester_targets t ON t.id = r.admin_id;
    DELETE r FROM `assets` r JOIN hrms_tester_targets t ON t.id = r.admin_id;
    DELETE r FROM `employees` r JOIN hrms_tester_targets t ON t.id = r.admin_id;

    DELETE a FROM admins a JOIN hrms_tester_targets t ON t.id = a.id
    WHERE a.tenant_id = company_id AND LOWER(TRIM(a.first_name)) LIKE 'tester%';
    IF ROW_COUNT() <> matched THEN
        SIGNAL SQLSTATE '45000' SET MESSAGE_TEXT = 'Account count changed. Rolling back.';
    END IF;
    DROP TEMPORARY TABLE hrms_tester_targets;
    IF do_commit = 1 THEN
        COMMIT;
        SELECT 'Committed' AS result, matched AS accounts_deleted;
    ELSE
        ROLLBACK;
        SELECT 'Dry run rolled back' AS result, matched AS accounts_matched;
    END IF;
END$$
DELIMITER ;

CALL hrms_remove_reviewed_testers_v1(@company, @reviewed, @apply);
DROP PROCEDURE hrms_remove_reviewed_testers_v1;
-- If CALL failed and the client stopped, run the DROP PROCEDURE above before retrying.
-- Restrictive references (e.g. IT custody, manager assignments) must be resolved
-- separately. Do not disable FK checks. No physical files or email-only logs are erased.
