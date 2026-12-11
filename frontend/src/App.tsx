import { Routes, Route } from "react-router-dom"
import Login from "@/pages/Login"
import Landing from "@/pages/Landing"
import Signup from "@/pages/Signup"
import Setup from "@/pages/Setup"
import Join from "@/pages/Join"
import Team from "@/pages/Team"
import MemberActivity from "@/pages/MemberActivity"
import Admin from "@/pages/Admin"
import Dashboard from "@/pages/Dashboard"
import Customers from "@/pages/Customers"
import CustomerDetail from "@/pages/CustomerDetail"
import Documents from "@/pages/Documents"
import Invoices from "@/pages/Invoices"
import InvoiceForm from "@/pages/InvoiceForm"
import InvoiceDetail from "@/pages/InvoiceDetail"
import Estimates from "@/pages/Estimates"
import EstimateForm from "@/pages/EstimateForm"
import EstimateDetail from "@/pages/EstimateDetail"
import RecurringInvoices from "@/pages/RecurringInvoices"
import RecurringInvoiceForm from "@/pages/RecurringInvoiceForm"
import RecurringInvoiceDetail from "@/pages/RecurringInvoiceDetail"
import ProductsServices from "@/pages/ProductsServices"
import Vendors from "@/pages/Vendors"
import Bills from "@/pages/Bills"
import BillForm from "@/pages/BillForm"
import BillDetail from "@/pages/BillDetail"
import Receipts from "@/pages/Receipts"
import CustomerStatements from "@/pages/CustomerStatements"
import BillFromTimesheets from "@/pages/BillFromTimesheets"
import Notifications from "@/pages/Notifications"
import { ProtectedRoute } from "@/lib/ProtectedRoute"
import { AppShell } from "@/components/AppShell"

function App() {
  return (
    <Routes>
      <Route path="/login" element={<Login />} />
      <Route path="/welcome" element={<Landing />} />
      <Route path="/signup" element={<Signup />} />
      <Route path="/join/:token" element={<Join />} />
      <Route element={<ProtectedRoute />}>
        {/* full-page screens without the sidebar */}
        <Route path="/setup" element={<Setup />} />
        <Route path="/admin" element={<Admin />} />
        <Route element={<AppShell />}>
          <Route path="/" element={<Dashboard />} />

          {/* Sales & Payments */}
          <Route path="/sales/invoices/new" element={<InvoiceForm key="new" />} />
          <Route path="/sales/invoices/:id/edit" element={<InvoiceForm key="edit" />} />
          <Route path="/sales/invoices/:id" element={<InvoiceDetail />} />
          <Route path="/sales/invoices" element={<Invoices />} />

          <Route path="/sales/estimates/new" element={<EstimateForm key="new" />} />
          <Route path="/sales/estimates/:id/edit" element={<EstimateForm key="edit" />} />
          <Route path="/sales/estimates/:id" element={<EstimateDetail />} />
          <Route path="/sales/estimates" element={<Estimates />} />

          <Route path="/sales/recurring/new" element={<RecurringInvoiceForm />} />
          <Route path="/sales/recurring/:id" element={<RecurringInvoiceDetail />} />
          <Route path="/sales/recurring" element={<RecurringInvoices />} />

          <Route path="/sales/bill-from-timesheets" element={<BillFromTimesheets />} />
          <Route path="/notifications" element={<Notifications />} />
          <Route path="/settings/team/:userId" element={<MemberActivity />} />
          <Route path="/settings/team" element={<Team />} />
          <Route path="/sales/documents" element={<Documents />} />
          <Route path="/sales/customer-statements" element={<CustomerStatements />} />
          <Route path="/sales/customers/:id" element={<CustomerDetail />} />
          <Route path="/sales/customers" element={<Customers />} />
          <Route path="/sales/products-services" element={<ProductsServices />} />

          {/* Purchases */}
          <Route path="/purchases/bills/new" element={<BillForm />} />
          <Route path="/purchases/bills/:id" element={<BillDetail />} />
          <Route path="/purchases/bills" element={<Bills />} />
          <Route path="/purchases/vendors" element={<Vendors />} />

          {/* Receipts */}
          <Route path="/receipts" element={<Receipts />} />
        </Route>
      </Route>
    </Routes>
  )
}

export default App