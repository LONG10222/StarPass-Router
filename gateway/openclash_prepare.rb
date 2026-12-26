# Load only a mapping of YAML primitives. Never instantiate YAML objects.
require 'yaml'
require_relative 'node_labels'
source, target, port, controller, dns, lan, dns_port, policy = ARGV
secret = STDIN.read
raise 'missing configuration' unless File.file?(source) && File.size(source) <= 32*1024*1024
config = YAML.safe_load(File.read(source), permitted_classes: [], permitted_symbols: [], aliases: true)
raise 'configuration must be a map' unless config.is_a?(Hash)

campus = 'StarPass Campus'
pin = lambda { |n| n['fingerprint'].to_s.delete(':').match?(/\A[0-9a-fA-F]{64}\z/) }
if policy == 'privacy'
  # Report only aggregate profile properties. No node names, resolver URLs or rules.
  group=config.fetch('proxy-groups').find { |g| g['name']==campus }
  raise 'Missing policy' unless group
  dns_cfg=config.fetch('dns',{})
  upstream=Array(dns_cfg['nameserver'])
  resolvers=upstream+Array(dns_cfg['fallback'])+Array(dns_cfg['direct-nameserver'])+
            (dns_cfg['nameserver-policy'] || {}).values.flatten
  encrypted=dns_cfg['enable']==true && !upstream.empty? &&
            resolvers.all? { |s| s.is_a?(String) && s.match?(%r{\A(?:https|tls|quic)://[^/]+}i) }
  direct=Array(config['rules']).count { |line| line.to_s.split(',').map(&:strip).include?('DIRECT') }
  puts [encrypted ? 1 : 0,direct].join(' ')
  exit
end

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
  candidates = (Array(default_group['proxies']) & node_names - client_notices(nodes)).reject do |name|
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

if policy == 'campus'
  raise 'No managed fallback' unless defined?(candidates) && candidates && candidates.length >= 2 && default_group['type']=='fallback'
  raise 'Reserved group name' if (groups+nodes).any? { |n| n['name']==campus }
  verified = nodes.select do |node|
    type=node['type'].to_s.downcase
    tls=%w[trojan hysteria2 hy2].include?(type) || (%w[vless vmess].include?(type) && node['tls']==true)
    tls && node.fetch('skip-cert-verify',false)==false && !node['reality-opts'] &&
      !node['dialer-proxy'] && !node['ca'] && !node['ca-str'] &&
      (!node.key?('fingerprint') || pin.call(node))
  end.map { |node| node['name'] }
  allowed=candidates & verified
  raise 'Need two TLS candidates' if allowed.length < 2
  groups << default_group.merge('name'=>campus,'proxies'=>allowed,'interval'=>120,'timeout'=>8000)
  # Only the private runtime profile changes. Keep domain rules and no-resolve intact.
  config['rules']=config['rules'].map do |line|
    next line unless line.is_a?(String)
    fields=line.split(',',-1)
    index=fields.last.strip=='no-resolve' ? -2 : -1
    next line unless fields[index]&.strip==default_group['name']
    fields[index]=campus
    fields.join(',')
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
  'enable'=>true, 'listen'=>'127.0.0.1:'+ (dns_port.to_s.empty? ? '18753' : dns_port), 'enhanced-mode'=>'redir-host', 'ipv6'=>false,
  'default-nameserver'=>[dns], 'proxy-server-nameserver'=>[dns]})
config['dns']['nameserver']=[dns] unless config['dns']['nameserver'].is_a?(Array) && !config['dns']['nameserver'].empty?
if lan == '127.0.0.1' && dns_port
  config.delete('external-ui')
  config.delete('external-ui-url')
  config['profile']={'store-selected'=>false,'store-fake-ip'=>false}
end
File.open(target, File::WRONLY|File::CREAT|File::TRUNC, 0600) {|f| f.write(YAML.dump(config)) }
