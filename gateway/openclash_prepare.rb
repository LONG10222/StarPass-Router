# Load only a mapping of YAML primitives. Never instantiate YAML objects.
require 'yaml'
source, target, port, controller, dns, lan, dns_port = ARGV
secret = STDIN.read
raise 'missing configuration' unless File.file?(source) && File.size(source) <= 32*1024*1024
config = YAML.safe_load(File.read(source), permitted_classes: [], permitted_symbols: [], aliases: true)
raise 'configuration must be a map' unless config.is_a?(Hash)

# In rule mode the final selector is the default Internet exit. Keep its
# name and the original rules, but do not pin that exit to one subscription
# node. Leave provider-backed and other specialised groups alone.
groups = Array(config['proxy-groups'])
match = Array(config['rules']).reverse.find { |rule| rule.is_a?(String) && rule.start_with?('MATCH,') }
default_group = groups.find { |group| group.is_a?(Hash) && group['name'] == match&.split(',')&.at(1)&.strip }
if config.fetch('mode', 'rule').to_s.downcase == 'rule' &&
   default_group && default_group['type'] == 'select' && Array(default_group['use']).empty?
  nodes = Array(config['proxies']).select { |node| node.is_a?(Hash) && node['name'].is_a?(String) }
  node_names = nodes.reject { |node| %w[direct reject reject-drop pass compatible].include?(node['type'].to_s.downcase) }
                    .map { |node| node['name'] }
  candidates = (Array(default_group['proxies']) & node_names).reject do |name|
    name.match?(/剩余流量|套餐到期|到期时间|流量重置|官网|更新订阅|traffic remaining|expire date/i)
  end
  if candidates.length >= 2
    ranking = lambda do |name|
      if name.match?(/香港|🇭🇰|\bHK\d*\b|Hong[ -]?Kong/i) then 0
      elsif name.match?(/日本|东京|大阪|🇯🇵|\bJP\d*\b|Japan/i) then 1
      else 2
      end
    end
    protocol = nodes.to_h { |node| [node['name'], node['type'].to_s.downcase] }
    candidates = candidates.each_with_index.sort_by do |name, index|
      [ranking.call(name), %w[hysteria2 hy2].include?(protocol[name]) ? 0 : 1, index]
    end.map(&:first)
    default_group.delete('default-selected')
    default_group.merge!(
      'type'=>'fallback', 'proxies'=>candidates, 'url'=>'https://www.gstatic.com/generate_204',
      'expected-status'=>204, 'interval'=>60, 'timeout'=>5000, 'lazy'=>true, 'max-failed-times'=>2
    )
    profile = config['profile'].is_a?(Hash) ? config['profile'] : {}
    config['profile'] = profile.merge('store-selected'=>false)
  end
end

config['port']=Integer(port)
config['socks-port']=0
config['mixed-port']=0
config['redir-port']=0
config['tproxy-port']=0
config['allow-lan']=false
config['bind-address']='127.0.0.1'
config['external-controller']=(secret.empty? ? '127.0.0.1' : lan)+':'+controller
config.delete('external-controller-tls')
config.delete('external-controller-unix')
config.delete('external-controller-pipe')
config['secret']=secret
config['tun']={'enable'=>false}
config['sniffer']={'enable'=>false}
config['ipv6']=false
config['routing-mark']=6666
config['dns']=(config['dns'].is_a?(Hash) ? config['dns'] : {}).merge({
  'enable'=>true, 'listen'=>'127.0.0.1:'+ (dns_port || '18753'), 'enhanced-mode'=>'redir-host', 'ipv6'=>false,
  'default-nameserver'=>[dns], 'proxy-server-nameserver'=>[dns]})
config['dns']['nameserver']=[dns] unless config['dns']['nameserver'].is_a?(Array) && !config['dns']['nameserver'].empty?
if lan == '127.0.0.1' && dns_port
  config.delete('external-ui')
  config.delete('external-ui-url')
  config['profile']={'store-selected'=>false,'store-fake-ip'=>false}
end
File.open(target, File::WRONLY|File::CREAT|File::TRUNC, 0600) {|f| f.write(YAML.dump(config)) }
