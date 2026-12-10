var invoice_item_row_counter = 1
var fuse_customers;
var fuse_products;

// ADDING INVOICE ROWS ===================================================
function add_invoice_item_row() {
    invoice_item_row_counter++;

    $('#invoice-form-items-table-body >tr:last').clone(true).insertAfter('#invoice-form-items-table-body >tr:last');
    $('#invoice-form-items-table-body >tr:last input').val('');

    $('#invoice-form-items-table-body >tr:last td')[0].innerHTML = invoice_item_row_counter
    update_amounts($('#invoice-form-items-table-body input[name=invoice-qty]:last'));
}

function setup_invoice_rows() {
    $("#invoice-form-addrow").click(function(event) {
        event.preventDefault();
        add_invoice_item_row();
    });

    for (var i = 0; i <= 4; i++) {
        add_invoice_item_row();
    }
}

// UPDATING INVOICE TOTALS ================================================

function update_invoice_totals() {
    const amountTypes = ['without-gst', 'sgst', 'cgst', 'igst', 'with-gst'];

    amountTypes.forEach(function(amountType) {
        let total = 0;
        $('input[name="invoice-amt-' + amountType + '"]').each(function() {
            total += parseFloat($(this).val());
        });
        $('input[name="invoice-total-amt-' + amountType + '"]').val(total.toFixed(2));
    });
}

function initialize_auto_calculation() {
    update_amounts($('#invoice-form-items-table-body input[name=invoice-qty]:first'));
    $('input[name=invoice-qty], input[name=invoice-gst-percentage], input[name=invoice-rate-with-gst]').change(function() {
        update_amounts($(this));
    });
}

function update_amounts(element) {
    const row = element.closest('tr');
    var product = row.find('input[name=invoice-product]').val();
    var qty = parseInt(row.find('input[name=invoice-qty]').val());
    var rate_with_gst = parseFloat(row.find('input[name=invoice-rate-with-gst]').val());
    var gst_percentage = parseFloat(row.find('input[name=invoice-gst-percentage]').val());

    var rate_without_gst = (rate_with_gst * 100.0) / (100.0 + gst_percentage);
    var amt_without_gst = rate_without_gst * qty;

    var sgst;
    var cgst;
    var igst;
    if (product == "") {
        sgst = 0;
        cgst = 0;
        igst = 0;
        amt_without_gst = 0;
    } else {
        if ($('input[name=igstcheck]').is(':checked')) {
            sgst = 0;
            cgst = 0;
            igst = amt_without_gst * gst_percentage / 100;
        } else {
            sgst = amt_without_gst * gst_percentage / 200;
            cgst = amt_without_gst * gst_percentage / 200;
            igst = 0;

        }
    }
    var amt_with_gst = amt_without_gst + cgst + sgst + igst;

    row.find('input[name=invoice-rate-without-gst]').val(rate_without_gst.toFixed(2));
    row.find('input[name=invoice-amt-without-gst]').val(amt_without_gst.toFixed(2));
    row.find('input[name=invoice-amt-sgst]').val(sgst.toFixed(2));
    row.find('input[name=invoice-amt-cgst]').val(cgst.toFixed(2));
    row.find('input[name=invoice-amt-igst]').val(igst.toFixed(2));
    row.find('input[name=invoice-amt-with-gst]').val(amt_with_gst.toFixed(2));

    update_invoice_totals();

}


// CUSTOMER SEARCH ========================================================

function customer_result_to_domstr(customer) {
    const result = $('<div>', {
        class: 'customer-search-result'
    }).data('customer', customer);
    $('<div>').text(customer.customer_name).appendTo(result);
    $('<div>').text(customer.customer_address).appendTo(result);
    $('<div>').text(customer.customer_phone).appendTo(result);
    $('<div>').text(customer.customer_gst).appendTo(result);
    return result;
}

function customer_result_click() {
    const customer = $(this).data('customer');
    $('#customer-name-input').val(customer.customer_name);
    $('#customer-address-input').val(customer.customer_address);
    $('#customer-phone-input').val(customer.customer_phone);
    $('#customer-gst-input').val(customer.customer_gst);
}

function initialize_fuse_customers_search_bar() {

    $(".customer_search_area").focusin(function() {
        $("#customer_search_bar").show();
        var input = $('.customer_search_input');
        var val = input.val();
        update_customer_search_bar(val);
    });

    $(document).bind('focusin click', function(e) {
        if ($(e.target).closest('#customer_search_bar, .customer_search_area').length) return;
        $('#customer_search_bar').hide();
    });

    $(".customer_search_input").on("input", function(e) {
        $("#customer_search_bar").show();
        var input = $(this);
        var val = input.val();
        update_customer_search_bar(val);
    });
}

function update_customer_search_bar(search_string) {

    const results = fuse_customers.search(search_string);

    $("#customer_search_bar").empty();
    for (var i = 0; i < results.length; i++) {
        $("#customer_search_bar").append(customer_result_to_domstr(results[i]));
    }
    $('.customer-search-result').click(customer_result_click);
}


function initialize_fuse_customers() {
    // fetch customer data
    $.getJSON("/customersjson", function(data) {
        var fuse_customer_options = {
            shouldSort: true,
            threshold: 0.6,
            location: 0,
            distance: 100,
            maxPatternLength: 32,
            minMatchCharLength: 1,
            keys: [
                "customer_name",
                "customer_address",
                "customer_gst",
            ]
        };
        fuse_customers = new Fuse(data, fuse_customer_options);

        // initialize the search bar
        initialize_fuse_customers_search_bar();
    });
}


// PRODUCT SEARCH ========================================================

var selected_item_input;

function product_result_to_domstr(product) {
    const result = $('<div>', {
        class: 'product-search-result'
    }).data('product', product);
    const details = [product.product_hsn, product.product_unit, product.product_gst_percentage];
    $('<div>').text(product.product_name).appendTo(result);
    $('<div>').text(details.join(' | ')).appendTo(result);
    return result;
}

function product_result_click() {
    const product = $(this).data('product');
    const row = selected_item_input.closest('tr');
    selected_item_input.val(product.product_name);
    row.find('input[name=invoice-hsn]').val(product.product_hsn);
    row.find('input[name=invoice-unit]').val(product.product_unit);
    row.find('input[name=invoice-rate-with-gst]').val(product.product_rate_with_gst);
    row.find('input[name=invoice-gst-percentage]').val(product.product_gst_percentage);
    update_amounts(selected_item_input);
}

function initialize_fuse_product_search_bar() {

    $(".product_search_area").focusin(function() {

        $("#product_search_bar").show();
        var input = $(this);
        selected_item_input = input;
        var val = input.val();
        update_product_search_bar(val);
    });

    $(document).bind('focusin click', function(e) {
        if ($(e.target).closest('#product_search_bar, .product_search_area').length) return;
        $('#product_search_bar').hide();
    });

    $(".product_search_input").on("input", function(e) {
        $("#product_search_bar").show();
        var input = $(this);
        var val = input.val();
        update_product_search_bar(val);
    });
}

function update_product_search_bar(search_string) {

    const results = fuse_products.search(search_string);

    $("#product_search_bar").empty();
    for (var i = 0; i < results.length; i++) {
        $("#product_search_bar").append(product_result_to_domstr(results[i]));
    }
    $('.product-search-result').click(product_result_click);
}


function initialize_fuse_products() {
    // fetch customer data
    $.getJSON("/productsjson", function(data) {
        var fuse_product_options = {
            shouldSort: true,
            threshold: 0.6,
            location: 0,
            distance: 100,
            maxPatternLength: 32,
            minMatchCharLength: 1,
            keys: [
                "product_name",
            ]
        };
        fuse_products = new Fuse(data, fuse_product_options);
        // initialize the search bar
        initialize_fuse_product_search_bar();
    });
}


// START =============================================================

$(document).ready(function() {

    // Initialize invoice row addition
    setup_invoice_rows();

    // Initialize customer search
    initialize_fuse_customers();

    // Initialize product search
    initialize_fuse_products();

    // Initialize auto calculation of amounts
    initialize_auto_calculation();

    // Initialize igst toggle
    $("input[name=igstcheck]").change(function() {
        $('input[name=invoice-qty]').each(function() {
            update_amounts($(this));
        });
    });

    // Show the invoice form
    $("#invoice-form")[0].hidden = false;

});
