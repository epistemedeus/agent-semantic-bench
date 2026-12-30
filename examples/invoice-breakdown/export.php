<?php
// Run only with the fixed numeric fixtures in grade.py. No WP bootstrap or persistence.
namespace WPO\IPS\EDI {
    class Document {
        public $order_document = null;
        public $order_tax_data = [
            2 => ['percentage'=>7, 'category'=>'S'],
            1 => ['percentage'=>19, 'category'=>'S']
        ];
        function __construct(public $order) {}
    }
}
namespace WPO\IPS\EDI\Standards {
    class EN16931 { static function get_vatex(){return [];} }
}
namespace Automattic\WooCommerce\Enums {
    class ProductTaxStatus { const TAXABLE='taxable'; }
}
namespace Automattic\WooCommerce\Utilities {
    class ArrayUtil { static function is_flat_scalar_array($a){return is_array($a);} }
    class MetaDataUtil { static function maybe_unserialize_no_classes($a){return $a;} }
}
namespace {
use WPO\IPS\EDI\Syntaxes\Ubl\Handlers\{TaxTotalHandler,LegalMonetaryTotalHandler};
use WPO\IPS\EDI\Syntaxes\Cii\Handlers\SupplyChainTradeTransaction\ApplicableHeaderTradeSettlementHandler;
const ABSPATH=__DIR__, WC_ROUNDING_PRECISION=6, WC_TAX_ROUNDING_MODE=PHP_ROUND_HALF_DOWN;
function wc_get_rounding_precision(){return 6;}
function wc_get_tax_rounding_mode(){return PHP_ROUND_HALF_DOWN;}
function add_filter(...$args){}
function apply_filters($k,$v,...$args){return $v;}
function sanitize_text_field($v){return $v;}
function absint($v){return abs((int)$v);}
function get_option($key,$default=false){
    return $key==='woocommerce_tax_round_at_subtotal' ? 'no' : $default;
}
function wpo_ips_edi_get_tax_data_from_fallback($k,...$args){
    return ['category'=>'S','scheme'=>'VAT','reason'=>'NONE'][$k];
}
function wpo_ips_edi_is_zero_tax_category($c){return $c==='Z';}
function wpo_wcpdf_order_is_vat_exempt($o){return false;}
function wpo_ips_edi_log($msg,...$args){$GLOBALS['logs'][]=$msg;}
class WC_Order_Item {
    function set_prop($k,$v){$this->extra_data[$k]=$v;}
    function get_prop($k,$ctx){return $this->extra_data[$k]??null;}
}
class WC_Abstract_Order {
    public $items=[];
    function __construct(public $amount){}
    function get_id(){return 0;}
    function get_items($types){return $this->items;}
    function get_total(){return $this->amount;}
    function get_currency(){return 'EUR';}
    function is_paid(){return true;}
}
foreach (['NumberUtil','wc-formatting-functions','class-wc-order-item-product',
          'class-wc-order-item-shipping','HandlerInterface','AbstractHandler',
          'AbstractUblHandler','AbstractCiiHandler','TaxTotalHandler',
          'LegalMonetaryTotalHandler','ApplicableHeaderTradeSettlementHandler'] as $f) {
    require $argv[1]."/$f.php";
}
class Observe extends TaxTotalHandler {
    function groups(){return $this->get_grouped_order_tax_data();}
    function line($item){
        $parts=$this->compute_item_price_parts($item,false);
        return [$this->format_decimal($parts['net_total']),
            $this->resolve_item_tax_meta($item)['percentage'],
            $item->get_taxes()['total'],$item->get_total_tax()];
    }
}
$out=[];
foreach(json_decode(stream_get_contents(STDIN),true,512,JSON_THROW_ON_ERROR) as $name=>[$amount,$rows]){
    $logs=[];
    $order=new WC_Abstract_Order($amount);
    $doc=new WPO\IPS\EDI\Document($order);
    $observe=new Observe($doc);
    foreach ($rows as [$kind,$net,$taxes]){
        $item=$kind==='p'?new WC_Order_Item_Product():new WC_Order_Item_Shipping();
        if ($kind==='p') $item->set_subtotal($net);
        $item->set_total($net);
        $item->set_taxes(['subtotal'=>$taxes,'total'=>$taxes]);
        $order->items[]=$item;
    }
    $cii=new ApplicableHeaderTradeSettlementHandler($doc);
    $out[$name]=[
        'lines'=>array_map([$observe,'line'],$order->items),
        'groups'=>$observe->groups(),
        'ubl'=>(new LegalMonetaryTotalHandler($doc))->handle((new TaxTotalHandler($doc))->handle([])),
        'cii'=>array_merge($cii->get_trade_tax(),[$cii->get_monetary_summation()]),
        'logs'=>array_values(array_unique($logs))
    ];
}
echo json_encode($out,JSON_THROW_ON_ERROR);
}
