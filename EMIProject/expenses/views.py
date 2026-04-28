import io
from datetime import date, datetime
from django.views import View
from django.views.generic import ListView, CreateView, UpdateView, DeleteView, DetailView, TemplateView
from django.urls import reverse_lazy
from django.http import HttpResponse
from .models import Expense
from django import forms
from django.contrib.auth.mixins import LoginRequiredMixin

class ExpenseForm(forms.ModelForm):
    class Meta:
        model = Expense
        fields = ['title', 'amount', 'category', 'date', 'receipt']
        widgets = {
            'date': forms.DateInput(attrs={'type': 'date', 'class': 'form-control'}),
            'title': forms.TextInput(attrs={'list': 'expense-titles', 'autocomplete': 'off', 'placeholder': 'e.g. Lunch, Uber, Rent', 'class': 'form-control'}),
            'amount': forms.NumberInput(attrs={'class': 'form-control'}),
            'category': forms.Select(attrs={'class': 'form-control'}),
            'receipt': forms.FileInput(attrs={'class': 'form-control', 'accept': 'image/*,.pdf'}),
        }
        labels = {
            'title': 'Expense Name',
            'amount': 'Amount (₹)',
            'date': 'Date of Expense',
            'receipt': 'Receipt/Bill (Optional)',
        }

class ExpenseListView(LoginRequiredMixin, ListView):
    model = Expense
    template_name = 'expenses/expense_list.html'
    context_object_name = 'expenses'
    ordering = ['-date']

    def get_context_data(self, **kwargs):
        context = super().get_context_data(**kwargs)
        from django.db.models import Sum
        import calendar
        
        today = date.today()
        first_day = today.replace(day=1)
        _, last_day = calendar.monthrange(today.year, today.month)
        
        # Monthly Outflow
        month_total = Expense.objects.filter(date__gte=first_day).aggregate(Sum('amount'))['amount__sum'] or 0
        context['month_total'] = float(month_total)
        context['month_count'] = Expense.objects.filter(date__gte=first_day).count()
        
        # Burn Rate (Daily Average)
        context['daily_burn'] = float(month_total) / today.day if today.day > 0 else 0
        
        # Projection (Burn Rate * Days in Month)
        context['projected_total'] = context['daily_burn'] * last_day
        
        # Budget context (using user income if available)
        try:
            profile = self.request.user.userprofile
            income = float(profile.monthly_income)
            context['budget_percent'] = (float(month_total) / income * 100) if income > 0 else 0
        except:
            context['budget_percent'] = 0

        context['monthly_summary'] = get_monthly_expense_summary()
        return context


def get_monthly_expense_summary():
    from django.db.models import Sum
    today = date.today()
    first_day = today.replace(day=1)
    qs = Expense.objects.filter(date__gte=first_day)
    summary = {
        'start_date': first_day,
        'end_date': today,
        'total_amount': float(qs.aggregate(Sum('amount'))['amount__sum'] or 0),
        'total_count': qs.count(),
        'daily_average': float(qs.aggregate(Sum('amount'))['amount__sum'] or 0) / today.day if today.day else 0,
        'categories': []
    }

    for code, label in Expense.CATEGORY_CHOICES:
        category_total = float(qs.filter(category=code).aggregate(Sum('amount'))['amount__sum'] or 0)
        category_count = qs.filter(category=code).count()
        if category_count > 0:
            summary['categories'].append({
                'category': label,
                'total': category_total,
                'count': category_count,
            })

    return summary

class ExpenseExportView(LoginRequiredMixin, View):
    def get(self, request, file_format):
        summary = get_monthly_expense_summary()
        expenses = Expense.objects.filter(date__gte=summary['start_date']).order_by('-date')

        if file_format == 'pdf':
            content = self.build_pdf(summary, expenses)
            filename = f"monthly-expense-summary-{summary['start_date'].strftime('%Y-%m')}.pdf"
            return HttpResponse(content, content_type='application/pdf', headers={
                'Content-Disposition': f'attachment; filename="{filename}"'
            })

        if file_format == 'excel':
            content = self.build_excel(summary, expenses)
            filename = f"monthly-expense-summary-{summary['start_date'].strftime('%Y-%m')}.xls"
            return HttpResponse(content, content_type='application/vnd.ms-excel; charset=utf-8', headers={
                'Content-Disposition': f'attachment; filename="{filename}"'
            })

        return HttpResponse(status=400)

    def build_excel(self, summary, expenses):
        rows = [
            '<html>',
            '<head><meta charset="UTF-8"></head>',
            '<body>',
            '<h2>Monthly Expense Summary</h2>',
            f'<p>Period: {summary["start_date"].strftime("%b %Y")}</p>',
            '<table border="1" cellpadding="6" cellspacing="0">',
            '<tr><th>Category</th><th>Total Amount</th><th>Transactions</th></tr>'
        ]

        for category in summary['categories']:
            rows.append(
                f'<tr><td>{category["category"]}</td><td>Rs. {category["total"]:,.2f}</td><td>{category["count"]}</td></tr>'
            )

        rows.extend([
            '</table>',
            '<br/>',
            f'<p><strong>Total Expenses:</strong> Rs. {summary["total_amount"]:,.2f}</p>',
            f'<p><strong>Transaction Count:</strong> {summary["total_count"]}</p>',
            f'<p><strong>Daily Average:</strong> Rs. {summary["daily_average"]:,.2f}</p>',
            f'<p><strong>Generated on:</strong> {datetime.now().strftime("%d %b %Y %H:%M")}</p>',
            '<br/>',
            '<h3>Transactions</h3>',
            '<table border="1" cellpadding="6" cellspacing="0">',
            '<tr><th>Date</th><th>Description</th><th>Category</th><th>Amount</th></tr>'
        ])

        for expense in expenses:
            rows.append(
                f'<tr><td>{expense.date.strftime("%d %b %Y")}</td><td>{expense.title}</td><td>{expense.get_category_display()}</td><td>Rs. {expense.amount:,.2f}</td></tr>'
            )

        rows.extend([
            '</table>',
            '</body>',
            '</html>'
        ])

        return '\n'.join(rows).encode('utf-8')

    def escape_pdf_text(self, text):
        return text.replace('\\', '\\\\').replace('(', '\\(').replace(')', '\\)')

    def build_pdf(self, summary, expenses):
        lines = [
            'Monthly Expense Summary',
            f'Period: {summary["start_date"].strftime("%b %Y")}',
            f'Total Expenses: Rs. {summary["total_amount"]:,.2f}',
            f'Transactions: {summary["total_count"]}',
            f'Daily Average: Rs. {summary["daily_average"]:,.2f}',
            '',
            'Category Breakdown:'
        ]

        for category in summary['categories']:
            lines.append(f'{category["category"]}: Rs. {category["total"]:,.2f} ({category["count"]} txns)')

        lines.append('')
        lines.append('Transactions:')

        display_expenses = expenses[:20]
        for expense in display_expenses:
            lines.append(f'{expense.date.strftime("%d %b")}: {expense.title} | {expense.get_category_display()} | Rs. {expense.amount:,.2f}')

        if len(expenses) > len(display_expenses):
            lines.append(f'...and {len(expenses) - len(display_expenses)} more transactions')

        lines.append('')
        lines.append(f'Generated on: {datetime.now().strftime("%d %b %Y %H:%M")}')

        content_lines = ['BT', '/F1 12 Tf', '50 780 Td', '-18 TL']
        for text in lines:
            content_lines.append(f'({self.escape_pdf_text(text)}) Tj T*')
        content_lines.append('ET')
        content_stream = '\n'.join(content_lines).encode('latin-1')

        offsets = []
        buffer = io.BytesIO()
        buffer.write(b'%PDF-1.4\n')

        def write_obj(obj_bytes):
            offsets.append(buffer.tell())
            buffer.write(obj_bytes)

        write_obj(b'1 0 obj\n<< /Type /Catalog /Pages 2 0 R >>\nendobj\n')
        write_obj(b'2 0 obj\n<< /Type /Pages /Kids [3 0 R] /Count 1 >>\nendobj\n')
        write_obj(b'3 0 obj\n<< /Type /Page /Parent 2 0 R /MediaBox [0 0 595 842] /Resources << /Font << /F1 4 0 R >> >> /Contents 5 0 R >>\nendobj\n')
        write_obj(b'4 0 obj\n<< /Type /Font /Subtype /Type1 /BaseFont /Helvetica >>\nendobj\n')

        stream_obj = b'5 0 obj\n<< /Length %d >>\nstream\n' % len(content_stream) + content_stream + b'\nendstream\nendobj\n'
        write_obj(stream_obj)

        xref_start = buffer.tell()
        buffer.write(b'xref\n0 6\n0000000000 65535 f \n')
        for offset in offsets:
            buffer.write(f'{offset:010d} 00000 n \n'.encode('latin-1'))

        buffer.write(b'trailer\n<< /Size 6 /Root 1 0 R >>\nstartxref\n')
        buffer.write(str(xref_start).encode('latin-1'))
        buffer.write(b'\n%%EOF\n')

        return buffer.getvalue()

class ExpenseSummaryView(LoginRequiredMixin, TemplateView):
    template_name = 'expenses/expense_summary.html'

    def get_context_data(self, **kwargs):
        context = super().get_context_data(**kwargs)
        summary = get_monthly_expense_summary()
        context['summary'] = summary
        context['expenses'] = Expense.objects.filter(date__gte=summary['start_date']).order_by('-date')
        return context

from core.services.whatsapp import WhatsAppService

class ExpenseCreateView(LoginRequiredMixin, CreateView):
    model = Expense
    form_class = ExpenseForm
    template_name = 'expenses/expense_form.html'
    success_url = reverse_lazy('expense_list')

    def form_valid(self, form):
        response = super().form_valid(form)
        
        # Check for High Value Expense (Alert Threshold: ₹5,000)
        if self.object.amount >= 5000:
            try:
                wa = WhatsAppService()
                # send_alert handles the message format and target
                wa.send_alert(self.request.user, self.object.title, self.object.amount)
            except Exception as e:
                print(f"Failed to send alert: {e}")
                
        return response

    def get_initial(self):
        initial = super().get_initial()
        # Pre-fill from GET params (e.g. from Scan & Pay)
        title = self.request.GET.get('title')
        amount = self.request.GET.get('amount')
        
        if title:
            initial['title'] = title
        if amount:
            initial['amount'] = amount
        return initial

    def get_context_data(self, **kwargs):
        context = super().get_context_data(**kwargs)
        # Get unique titles from past expenses
        existing_titles = list(Expense.objects.values_list('title', flat=True).distinct())
        # Common defaults
        defaults = ['Lunch', 'Dinner', 'Groceries', 'Uber', 'Fuel', 'Rent', 'Electricity', 'Internet', 'Movies', 'Coffee', 'Medicine']
        
        context['suggested_titles'] = sorted(list(set(existing_titles + defaults)))
        context['page_title'] = 'Add New Expense'
        context['button_text'] = 'Save Expense'
        return context

class ExpenseUpdateView(LoginRequiredMixin, UpdateView):
    model = Expense
    form_class = ExpenseForm
    template_name = 'expenses/expense_form.html'
    success_url = reverse_lazy('expense_list')

    def get_context_data(self, **kwargs):
        context = super().get_context_data(**kwargs)
        context['page_title'] = 'Edit Expense'
        context['button_text'] = 'Update Expense'
        return context

class ExpenseDeleteView(LoginRequiredMixin, DeleteView):
    model = Expense
    template_name = 'expenses/expense_confirm_delete.html'
    success_url = reverse_lazy('expense_list')

class ExpenseDetailView(LoginRequiredMixin, DetailView):
    model = Expense
    template_name = 'expenses/expense_detail.html'
    context_object_name = 'expense'

from .models import RecurringExpense

class RecurringExpenseForm(forms.ModelForm):
    class Meta:
        model = RecurringExpense
        fields = ['title', 'amount', 'recurrence_type', 'category', 'payment_date', 'frequency', 'start_date', 'is_active']
        widgets = {
            'title': forms.TextInput(attrs={'class': 'form-control', 'placeholder': 'e.g. Netflix, Rent'}),
            'amount': forms.NumberInput(attrs={'class': 'form-control'}),
            'recurrence_type': forms.Select(attrs={'class': 'form-control', 'onchange': 'toggleCategory(this)'}),
            'category': forms.Select(attrs={'class': 'form-control'}),
            'payment_date': forms.NumberInput(attrs={'class': 'form-control', 'min': 1, 'max': 31, 'placeholder': 'Day (1-31)'}),
            'frequency': forms.Select(attrs={'class': 'form-control'}),
            'start_date': forms.DateInput(attrs={'type': 'date', 'class': 'form-control'}),
            'is_active': forms.CheckboxInput(attrs={'class': 'form-check-input', 'style': 'margin-left: 0;'})
        }

class RecurringExpenseListView(LoginRequiredMixin, ListView):
    model = RecurringExpense
    template_name = 'expenses/recurring_list.html'
    context_object_name = 'recurring_expenses'
    ordering = ['-start_date']

class RecurringExpenseCreateView(LoginRequiredMixin, CreateView):
    model = RecurringExpense
    form_class = RecurringExpenseForm
    template_name = 'expenses/recurring_form.html'
    success_url = reverse_lazy('recurring_list')

    def get_context_data(self, **kwargs):
        context = super().get_context_data(**kwargs)
        context['page_title'] = 'Add Recurring Expense'
        context['button_text'] = 'Setup Automation'
        return context

class RecurringExpenseUpdateView(LoginRequiredMixin, UpdateView):
    model = RecurringExpense
    form_class = RecurringExpenseForm
    template_name = 'expenses/recurring_form.html'
    success_url = reverse_lazy('recurring_list')

    def get_context_data(self, **kwargs):
        context = super().get_context_data(**kwargs)
        context['page_title'] = 'Edit Recurring Expense'
        context['button_text'] = 'Update Automation'
        return context

class RecurringExpenseDeleteView(LoginRequiredMixin, DeleteView):
    model = RecurringExpense
    template_name = 'expenses/expense_confirm_delete.html'
    success_url = reverse_lazy('recurring_list')
