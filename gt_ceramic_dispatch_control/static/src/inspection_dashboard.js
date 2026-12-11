import { Component, onWillStart, onWillUnmount, proxy, useProps } from "@odoo/owl";
import { registry } from "@web/core/registry";
import { useService } from "@web/core/utils/hooks";
import { standardActionServiceProps } from "@web/webclient/actions/action_plugin";
import { _t } from "@web/core/l10n/translation";
import { user } from "@web/core/user";

export class InspectionDashboard extends Component {
    static template = "gt_ceramic_dispatch_control.InspectionDashboard";
    props = useProps(standardActionServiceProps);

    setup() {
        this.orm = useService("orm");
        this.action = useService("action");
        this.state = proxy({ loading: true, error: "", data: null, options: {}, filters: {}, offset: 0, period: "all", grain: "month", metric: "shipments" });
        this.sequence = 0;
        this.optionSequence = {};
        this.optionEpoch = 0;
        this.filterFields = [
            ["company_ids", _t("Company")], ["warehouse_id", _t("Warehouse")],
            ["customer_id", _t("Customer")], ["product_id", _t("Product")],
            ["shade_id", _t("Shade")], ["calibre_id", _t("Calibre")],
        ];
        onWillStart(() => this.refresh(true));
        onWillUnmount(() => { this.sequence++; this.optionEpoch++; });
    }

    async refresh(loadOptions = false) {
        const request = ++this.sequence;
        this.state.loading = true;
        this.state.error = "";
        const filters = { ...this.state.filters };
        try {
            const data = await this.orm.call("gt.ceramic.dispatch", "get_management_dashboard", [filters, this.state.offset, this.state.grain, this.state.metric]);
            const options = loadOptions ? await this.orm.call("gt.ceramic.dispatch", "get_management_filter_options", [filters.company_ids || null]) : this.state.options;
            if (request === this.sequence) {
                this.state.data = data;
                this.state.options = options;
            }
        } catch {
            if (request === this.sequence) {
                this.state.data = null;
                this.state.error = _t("Dispatch reporting could not be loaded. Check your filters and access, then refresh.");
            }
        } finally {
            if (request === this.sequence) this.state.loading = false;
        }
    }

    async changeFilter(key, event) {
        const value = event.target.value;
        if (key === "company_ids") {
            this.optionEpoch++;
            const { date_from, date_to } = this.state.filters;
            const selected = event.target.selectedOptions ? Array.from(event.target.selectedOptions).map((option) => option.value).filter(Boolean).map(Number) : (value ? [Number(value)] : []);
            this.state.filters = selected.length ? { company_ids: selected } : {};
            if (date_from) this.state.filters.date_from = date_from;
            if (date_to) this.state.filters.date_to = date_to;
        } else if (value) {
            this.state.filters[key] = ["dispatch_status", "severity", "concession_state", "concession_date"].includes(key) ? value : Number(value);
        } else {
            delete this.state.filters[key];
        }
        this.state.offset = 0;
        await this.refresh(key === "company_ids");
    }

    async dateChange(key, event) {
        this.state.period = "custom";
        this.state.filters[key] = event.target.value;
        this.state.offset = 0;
        await this.refresh();
    }

    async shortcut(event) {
        const { DateTime } = luxon;
        const today = DateTime.now().setZone(user.context.tz || "UTC").startOf("day");
        const mode = event.target.value;
        this.state.period = mode;
        if (mode === "all") {
            delete this.state.filters.date_from;
            delete this.state.filters.date_to;
        } else if (mode !== "custom") {
            const start = mode === "week" ? today.startOf("week") : mode === "month" ? today.startOf("month") : mode === "30" ? today.minus({ days: 29 }) : today;
            const end = mode === "week" ? today.endOf("week") : mode === "month" ? today.endOf("month") : today;
            this.state.filters.date_from = start.toISODate();
            this.state.filters.date_to = end.toISODate();
        }
        this.state.offset = 0;
        await this.refresh();
    }

    async page(direction) {
        this.state.offset = Math.max(0, this.state.offset + direction * 20);
        await this.refresh();
    }

    async trendChange(key, event) {
        this.state[key] = event.target.value;
        await this.refresh();
    }

    async searchOptions(key, event) {
        const epoch = this.optionEpoch;
        const request = (this.optionSequence[key] || 0) + 1;
        this.optionSequence[key] = request;
        try {
            const choices = await this.orm.call("gt.ceramic.dispatch", "search_management_filter_options", [key, event.target.value, this.state.filters.company_ids || null]);
            if (this.optionEpoch === epoch && this.optionSequence[key] === request) this.state.options[key] = choices;
        } catch {
            if (this.optionEpoch === epoch && this.optionSequence[key] === request) this.state.error = _t("Filter choices could not be loaded. Check access and try again.");
        }
    }

    format(value) {
        return value === null || value === undefined ? _t("Not available") : Number(value).toLocaleString(undefined, { maximumFractionDigits: 4 });
    }

    openInspection() {
        return this.action.doAction({ type: "ir.actions.act_window", name: _t("Independent Inspection Queue"),
            res_model: "gt.ceramic.dispatch", views: [[this.state.data.inspection_view_id, "list"], [false, "form"]],
            domain: this.state.data.inspection_domain });
    }

    openDomain(domain, model = "stock.picking") {
        return this.action.doAction({ type: "ir.actions.act_window", name: _t("Physical Verification Reporting"),
            res_model: model, views: [[false, "list"], [false, "form"]], domain });
    }

    openRecord(id, model = "stock.picking") {
        return this.action.doAction({ type: "ir.actions.act_window", res_model: model, res_id: id, views: [[false, "form"]] });
    }
}

registry.category("actions").add("gt_ceramic_dispatch_control.inspection_dashboard", InspectionDashboard);
